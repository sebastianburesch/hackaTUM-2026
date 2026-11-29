"""BE-09 code graph and module partition steps."""

from collections import Counter, defaultdict
from pathlib import PurePosixPath

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.community import ami, louvain, modularity, nmi
from app.domain.ids import path_of, repo_id
from app.domain.models.graph import CodeGraph, EntityKind, MisplacedCandidate, ModuleInfo, ModulePartition
from app.domain.models.inventory import FileInventory, RepoProfile
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.parse import DependencyEdges, LocTable
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.model.graph import IMPORTS, build_graph
from app.steps.model.partition import PartitionParams, partition


class ModelStep(PipelineStep):
    module_id = "be-09"
    stage = Stage.MODEL
    scope = Scope.SNAPSHOT
    version = "1.0.0"
    Params = PartitionParams


@register_step
class Graph(ModelStep):
    id = "model.graph"
    provides = ("model.graph",)
    requires = ("syntax.files", "deps.internal", "inventory.files")
    optional_requires = ("metrics.loc", "repo.profile")

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, PartitionParams)
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        syntax = ctx.inputs.get("syntax.files", SyntaxIndex)
        deps = ctx.inputs.get("deps.internal", DependencyEdges)
        loc = ctx.inputs.maybe("metrics.loc", LocTable)
        profile = ctx.inputs.maybe("repo.profile", RepoProfile)
        groups = partition(inventory, syntax, profile, loc.code_lines() if loc else {}, ctx.languages, params)
        return StepResult(artifacts={"model.graph": build_graph(ctx, inventory, syntax, deps, loc, groups)})


def graph_groups(graph: CodeGraph) -> tuple[tuple[ModuleInfo, ...], dict[str, str]]:
    buckets: dict[str, list[str]] = defaultdict(list)
    assignment: dict[str, str] = {}
    for entity in graph.entities_of_kind(EntityKind.FILE):
        parent = graph.entity_index.get(entity.parent_id or "")
        while parent is not None and parent.kind is not EntityKind.MODULE:
            parent = graph.entity_index.get(parent.parent_id or "")
        if parent is not None:
            assignment[entity.id] = parent.id
            buckets[parent.id].append(entity.id)
    modules = []
    for entity in graph.entities_of_kind(EntityKind.MODULE):
        files = buckets.get(entity.id, [])
        root_paths = tuple(sorted({str(PurePosixPath(path_of(file) or ".").parent) for file in files}))
        feature = entity.attributes.get("feature_group")
        scope = entity.attributes.get("subsystem")
        modules.append(
            ModuleInfo(
                id=entity.id,
                name=entity.name,
                language=entity.language,
                root_paths=root_paths,
                subsystem=scope if isinstance(scope, str) else None,
                file_count=len(files),
                code_lines=sum(
                    int(graph.entity_index[file].attributes.get("code_lines", 0)) for file in files
                ),
                feature_group=feature if isinstance(feature, str) else None,
            )
        )
    return tuple(modules), assignment


def misplaced_files(
    assignment: dict[str, str],
    communities: dict[str, int],
    edges: list[tuple[str, str, float]],
    threshold: float,
) -> tuple[MisplacedCandidate, ...]:
    membership: dict[int, Counter[str]] = defaultdict(Counter)
    connection: dict[str, defaultdict[str, float]] = defaultdict(lambda: defaultdict(float))
    for file, community in communities.items():
        membership[community][assignment[file]] += 1
    for left, right, weight in edges:
        connection[left][assignment[right]] += weight
        connection[right][assignment[left]] += weight
    candidates = []
    for file, neighbors in sorted(connection.items()):
        own = assignment[file]
        target, weight = min(neighbors.items(), key=lambda item: (-item[1], item[0]))
        share = weight / sum(neighbors.values())
        group = membership[communities[file]]
        agreement = group[target] / sum(group.values())
        if target != own and share >= threshold and agreement > 0.5:
            candidates.append(
                MisplacedCandidate(
                    file_id=file,
                    current_module=own,
                    suggested_module=target,
                    edge_share=share,
                    confidence=agreement,
                )
            )
    return tuple(candidates)


@register_step
class Modules(ModelStep):
    id = "model.modules"
    provides = ("model.modules", "metrics/model.modules")
    requires = ("model.graph", "inventory.files")
    optional_requires = ("syntax.files", "metrics.loc", "repo.profile")

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, PartitionParams)
        graph = ctx.inputs.get("model.graph", CodeGraph)
        groups, assignment = graph_groups(graph)
        edges = [
            (edge.source, edge.target, edge.weight)
            for edge in graph.edges
            if edge.kind in IMPORTS
            and edge.source in assignment
            and edge.target in assignment
            and edge.weight > 0
        ]
        communities = louvain(assignment, edges, ctx.seed % (2**32)) if edges else {}
        structural = [assignment[file] for file in sorted(communities)]
        clustered = [communities[file] for file in sorted(communities)]
        root = graph.entity_index.get(repo_id())
        attributes = root.attributes if root is not None else {}
        depth = attributes.get("partition_depth")
        model = ModulePartition(
            modules=groups,
            assignment=assignment,
            clusters=communities,
            modularity_q=modularity(assignment, edges, assignment),
            ami=ami(structural, clustered),
            nmi=nmi(structural, clustered),
            partition_reason=str(attributes.get("partition_reason", "graph hierarchy")),
            depth=depth if isinstance(depth, int) else None,
            misplaced=misplaced_files(assignment, communities, edges, params.misplaced_share),
        )
        metrics = (
            MetricRow(metric_id="modularity_q", entity_id=repo_id(), value=model.modularity_q),
            *(
                MetricRow(metric_id="module_file_count", entity_id=group.id, value=group.file_count)
                for group in groups
            ),
        )
        return StepResult(
            artifacts={"model.modules": model},
            metrics=MetricTable(step_id=self.id, rows=metrics),
        )


STEPS: tuple[type[PipelineStep], ...] = (Graph, Modules)
