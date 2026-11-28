"""``analyze.dataflow`` and ``explain.view.dataflow`` (BE-19): "Folge den Daten" [POC: ``compute_dataflow``].

For every domain entity (annotation ``Entity``/``Document``/``Table``/``Embeddable`` or an ORM base class) the path
through the layers ``entity → repository → service → resource → client → ui``:

- repository/service/resource: direct users of the entity type with that role, services also through the flow's
  repositories, resources also through the flow's services (file dependencies from ``model.graph``)
- client: callers of the resources' endpoints (``contracts.index`` matches, across repos in a system analysis)
- ui: importers of the clients

Roles come from the architecture layer of the file (``model.architecture``) and naming/annotation conventions.
``reach`` = number of distinct files reached outside the entity file. Entity leaks (D5): resource files whose
endpoint signatures mention the entity type. Flows sorted by reach, at most 60; ≤ 40 files per layer, ranked by
number of importers.
"""

import re
from collections import defaultdict
from itertools import pairwise
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.ids import file_id, path_of, symbol_id
from app.domain.models.analysis import DataFlow, DataFlowSet, FlowLayer, FlowLayerFiles
from app.domain.models.architecture import ArchitectureModel
from app.domain.models.common import Layer
from app.domain.models.contracts import ContractIndex
from app.domain.models.graph import CodeGraph, EdgeKind, EntityKind
from app.domain.models.syntax import SyntaxFile, SyntaxIndex, TypeDecl
from app.domain.models.views import DataflowEntry, DataflowView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult

ENTITY_ANNOTATIONS = frozenset({"Entity", "Document", "Table", "Embeddable", "MappedSuperclass", "Node"})
ORM_BASES = frozenset(
    {"Base", "Model", "db.Model", "models.Model", "DeclarativeBase", "SQLModel", "Document", "BaseEntity"}
)
DEPENDENCY_KINDS = frozenset(
    {EdgeKind.IMPORTS, EdgeKind.REFERENCES, EdgeKind.USES_TYPE, EdgeKind.CALLS, EdgeKind.INHERITS}
)
REPOSITORY_NAME = re.compile(r"(Repository|Repo|Dao|DAO|Store|Mapper)(Impl)?$|(_repository|_dao|_repo)$")
SERVICE_NAME = re.compile(r"(Service|UseCase|Manager|Facade|Handler)(Impl)?$|(_service|_use_case)$")
RESOURCE_NAME = re.compile(
    r"(Controller|Resource|Endpoint|Api|Router|Routes|View)$|(_controller|_router|_views?)$"
)
REPOSITORY_ANNOTATIONS = frozenset({"Repository"})
SERVICE_ANNOTATIONS = frozenset({"Service", "Transactional", "Component", "Injectable"})
RESOURCE_ANNOTATIONS = frozenset({"RestController", "Controller", "Path", "RequestMapping"})
LAYER_ORDER: tuple[FlowLayer, ...] = ("entity", "repository", "service", "resource", "client", "ui")
MAX_LAYER_FILES = 40


def is_entity(decl: TypeDecl) -> bool:
    return bool(ENTITY_ANNOTATIONS & set(decl.annotations)) or (decl.superclass or "") in ORM_BASES


def _stem(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return name.split(".", 1)[0]


def role_of(file: SyntaxFile, layer: Layer | None) -> str | None:
    """``repository``, ``service`` or ``resource`` (``None`` = none of them)."""
    annotations = {a for t in file.types for a in t.annotations}
    names = [t.name for t in file.types] or [_stem(file.path)]
    supers = {s for t in file.types for s in (t.superclass, *t.interfaces) if s}
    if file.endpoints or RESOURCE_ANNOTATIONS & annotations or any(RESOURCE_NAME.search(n) for n in names):
        return "resource"
    if (
        REPOSITORY_ANNOTATIONS & annotations
        or any(REPOSITORY_NAME.search(n) for n in names)
        or any(s.split("<")[0].endswith("Repository") for s in supers)
        or layer is Layer.PERSISTENCE
    ):
        return "repository"
    if (
        SERVICE_ANNOTATIONS & annotations
        or any(SERVICE_NAME.search(n) for n in names)
        or layer is Layer.APPLICATION
    ):
        return "service"
    if layer is Layer.PRESENTATION:
        return "resource"
    return None


class FileGraph:
    """File-level dependency graph (``source depends on target``) lifted from ``model.graph``."""

    def __init__(self, graph: CodeGraph) -> None:
        parents = {e.id: e.parent_id for e in graph.entities}

        def file_of(entity: str) -> str | None:
            seen = 0
            current: str | None = entity
            while current is not None and seen < 16:
                if current.startswith("file:"):
                    return current
                current = parents.get(current)
                seen += 1
            return None

        self.uses: dict[str, set[str]] = defaultdict(set)
        self.used_by: dict[str, set[str]] = defaultdict(set)
        self.edge_count: dict[tuple[str, str], int] = defaultdict(int)
        for edge in graph.edges:
            if edge.kind not in DEPENDENCY_KINDS:
                continue
            a, b = file_of(edge.source), file_of(edge.target)
            if a and b and a != b:
                self.uses[a].add(b)
                self.used_by[b].add(a)
                self.edge_count[(a, b)] += 1
        self.symbols: dict[tuple[str, str], str] = {}
        for entity in graph.entities:
            if entity.kind in (EntityKind.CLASS, EntityKind.INTERFACE) and entity.parent_id:
                self.symbols[(entity.parent_id, entity.name)] = entity.id

    def between(self, a: set[str], b: set[str]) -> int:
        return sum(n for (x, y), n in self.edge_count.items() if (x in a and y in b) or (x in b and y in a))


def _mentions(text: str | None, name: str) -> bool:
    return bool(text) and re.search(rf"(?<![\w.]){re.escape(name)}(?!\w)", text or "") is not None


class FlowParams(StepParams):
    max_flows: int = Field(default=60, ge=1, le=60)


@register_step
class DataflowStep(PipelineStep):
    id: ClassVar[str] = "analyze.dataflow"
    module_id: ClassVar[str] = "be-19"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("contracts.index", "model.graph", "syntax.files")
    optional_requires: ClassVar[tuple[str, ...]] = ("model.architecture",)
    provides: ClassVar[tuple[str, ...]] = ("contracts.dataflow",)
    Params: ClassVar[type[StepParams]] = FlowParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, FlowParams)
        index = ctx.inputs.get("contracts.index", ContractIndex)
        graph = ctx.inputs.get("model.graph", CodeGraph)
        syntax = ctx.inputs.get("syntax.files", SyntaxIndex)
        architecture = ctx.inputs.maybe("model.architecture", ArchitectureModel)
        return StepResult(
            artifacts={
                "contracts.dataflow": compute_dataflow(index, graph, syntax, architecture, params.max_flows)
            }
        )


def compute_dataflow(
    index: ContractIndex,
    graph: CodeGraph,
    syntax: SyntaxIndex,
    architecture: ArchitectureModel | None,
    max_flows: int = 60,
) -> DataFlowSet:
    files = {file_id(f.path): f for f in syntax.files if not f.is_test}
    layers = architecture.file_layers if architecture else {}
    roles = {fid: role_of(f, layers.get(fid)) for fid, f in files.items()}
    fg = FileGraph(graph)
    endpoints_by_file: dict[str, list[str]] = defaultdict(list)
    for endpoint in index.endpoints:
        endpoints_by_file[file_id(endpoint.span.path)].append(endpoint.id)
    endpoint_file = {e.id: file_id(e.span.path) for e in index.endpoints}
    calls = {c.id: c for c in index.calls}

    flows: list[DataFlow] = []
    for fid, file in sorted(files.items()):
        for decl in file.types:
            if not is_entity(decl):
                continue
            name = decl.name
            direct = {u for u in fg.used_by.get(fid, set()) if u in files}
            direct |= {other for other, f in files.items() if other != fid and name in f.type_refs}
            repositories = {u for u in direct if roles.get(u) == "repository"}
            services = {u for u in direct if roles.get(u) == "service"}
            services |= {
                u for r in repositories for u in fg.used_by.get(r, set()) if roles.get(u) == "service"
            }
            resources = {u for u in direct if roles.get(u) == "resource"}
            resources |= {u for s in services for u in fg.used_by.get(s, set()) if roles.get(u) == "resource"}
            flow_endpoints = sorted({e for r in resources for e in endpoints_by_file.get(r, [])})
            wanted = set(flow_endpoints)
            matched = [m for m in index.matches if m.endpoint_id in wanted and m.call_id in calls]
            http_calls = sorted({m.call_id for m in matched})
            clients = {file_id(calls[m.call_id].span.path) for m in matched}
            ui = {u for c in clients for u in fg.used_by.get(c, set())} - clients
            leaks = sorted(
                path_of(r) or r
                for r in resources
                if r in files
                and any(
                    s.is_endpoint
                    and (_mentions(s.return_type, name) or any(_mentions(p, name) for p in s.parameter_types))
                    for s in files[r].signatures
                )
            )
            members: dict[FlowLayer, set[str]] = {
                "entity": {fid},
                "repository": repositories,
                "service": services - {fid},
                "resource": resources - {fid},
                "client": clients,
                "ui": ui,
            }
            layer_files = tuple(
                FlowLayerFiles(
                    layer=layer,
                    files=tuple(
                        path_of(f) or f
                        for f in sorted(members[layer], key=lambda f: (-len(fg.used_by.get(f, set())), f))[
                            :MAX_LAYER_FILES
                        ]
                    ),
                    total=len(members[layer]),
                )
                for layer in LAYER_ORDER
                if members[layer]
            )
            layer_edges: dict[str, int] = {}
            for a, b in pairwise(LAYER_ORDER):
                if not members[a] or not members[b]:
                    continue
                count = (
                    sum(1 for m in matched if endpoint_file.get(m.endpoint_id) in members[a])
                    if (a, b) == ("resource", "client")
                    else fg.between(members[a], members[b])
                )
                if count:
                    layer_edges[f"{a}->{b}"] = count
            reached = set().union(*(members[layer] for layer in LAYER_ORDER[1:])) - {fid}
            entity_id = fg.symbols.get((fid, name)) or symbol_id(file.language, decl.qualified_name)
            flows.append(
                DataFlow(
                    entity_id=entity_id,
                    entity_name=name,
                    reach=len(reached),
                    layers=layer_files,
                    endpoints=tuple(flow_endpoints),
                    http_calls=tuple(http_calls),
                    entity_leaks=tuple(leaks),
                    layer_edges=layer_edges,
                )
            )
    flows.sort(key=lambda f: (-f.reach, f.entity_name, f.entity_id))
    return DataFlowSet(flows=tuple(flows[:max_flows]))


@register_step
class DataflowViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.dataflow"
    module_id: ClassVar[str] = "be-19"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("contracts.dataflow",)
    optional_requires: ClassVar[tuple[str, ...]] = ("contracts.index",)
    provides: ClassVar[tuple[str, ...]] = ("view.dataflow",)
    Params: ClassVar[type[StepParams]] = StepParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        flows = ctx.inputs.get("contracts.dataflow", DataFlowSet)
        index = ctx.inputs.maybe("contracts.index", ContractIndex)
        endpoints = {e.id: e for e in index.endpoints} if index else {}
        entries = tuple(
            DataflowEntry(
                entity_id=flow.entity_id,
                entity_name=flow.entity_name,
                reach=flow.reach,
                layers={layer.layer: layer.files for layer in flow.layers},
                endpoints=tuple(endpoints[e] for e in flow.endpoints if e in endpoints),
                leaks=flow.entity_leaks,
            )
            for flow in flows.flows
        )
        return StepResult(artifacts={"view.dataflow": DataflowView(flows=entries)})
