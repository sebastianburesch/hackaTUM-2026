"""Coupling, propagation, co-change-weighted blast radius and erosion."""

from collections import defaultdict
from math import ceil

import networkx as nx
from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.graph import fan_in_out, pagerank, to_networkx, transitive_closure_bitsets
from app.domain.models.graph import CodeGraph, EdgeKind, EntityKind, ModulePartition
from app.domain.models.history import CoChangeTable
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import StepParams, StepResult
from app.steps.structure.cycles import instability
from app.steps.structure.projection import REPO, Level, Projection, StructureStep


@register_step
class Coupling(StructureStep):
    id = "analyze.coupling"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    requires = ("model.graph", "model.modules")
    provides = ("metrics/analyze.coupling", "findings/analyze.coupling")

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        graph = ctx.inputs.get("model.graph", CodeGraph)
        modules = ctx.inputs.get("model.modules", ModulePartition)
        projection = Projection(graph, modules)
        values: dict[tuple[str, str], float | int | None] = {}
        builder = ctx.findings.for_step(self)
        for level in ("file", "module"):
            nodes, arcs = projection.nodes(level), projection.arcs(level)
            degree = fan_in_out(nodes, arcs)
            weighted = fan_in_out(nodes, arcs, weighted=True)
            ranks = pagerank(nodes, arcs)
            for node in nodes:
                incoming, outgoing = degree[node]
                values["fan_in", node] = incoming
                values["fan_out", node] = outgoing
                values["fan_in_weighted", node], values["fan_out_weighted", node] = weighted[node]
                values["pagerank", node] = ranks[node]
            if ctx.snapshot.is_head and nodes:
                central = nx.betweenness_centrality(
                    to_networkx(nodes, arcs),
                    k=min(128, len(nodes)),
                    seed=ctx.seed % (2**32),
                )
                values.update({("betweenness", node): float(score) for node, score in central.items()})
            if level == "file":
                in_degrees = sorted(value[0] for value in degree.values())
                out_degrees = sorted(value[1] for value in degree.values())
                if not in_degrees:
                    continue
                threshold = ceil(len(in_degrees) * 0.95) - 1
                hubs = sorted(
                    (
                        node
                        for node, (incoming, outgoing) in degree.items()
                        if incoming >= in_degrees[threshold]
                        and outgoing >= out_degrees[threshold]
                        and incoming + outgoing >= 10
                    ),
                    key=lambda node: (-sum(degree[node]), node),
                )
                for node in hubs[:5]:
                    builder.add(
                        rule_id="ARCH-005",
                        entities=(node,),
                        primary_span=projection.files[node].span,
                        facts=(
                            self.fact("fan_in", node, degree[node][0], "Eingehende Abhängigkeiten"),
                            self.fact("fan_out", node, degree[node][1], "Ausgehende Abhängigkeiten"),
                        ),
                    )
                continue
            scores = {node: instability(*degree[node]) for node in nodes}
            abstracts: dict[str, list[bool]] = defaultdict(list)
            for entity in graph.entities:
                if entity.kind not in {EntityKind.CLASS, EntityKind.INTERFACE} or not entity.span:
                    continue
                if module := modules.assignment.get(f"file:{entity.span.path}"):
                    abstracts[module].append(
                        entity.kind is EntityKind.INTERFACE or bool(entity.attributes.get("abstract"))
                    )
            edges_by_source = defaultdict(list)
            for edge in projection.module_edges:
                edges_by_source[edge.source].append(edge)
            for node in nodes:
                score = scores[node]
                values["instability", node] = score
                abstractness = sum(abstracts[node]) / len(abstracts[node]) if abstracts[node] else None
                values["abstractness", node] = abstractness
                distance = abs(abstractness + score - 1) if abstractness is not None else None
                values["distance_main_sequence", node] = distance
                outliers = [edge for edge in edges_by_source[node] if scores[edge.target] - score >= 0.3]
                if score <= 0.35 and degree[node][0] >= 3 and outliers:
                    builder.add(
                        rule_id="ARCH-004",
                        entities=(node, *(edge.target for edge in outliers)),
                        anchor=node,
                        edges=outliers,
                        facts=(self.fact("instability", node, score, "Instabilität des Quellmoduls"),),
                    )
                incoming_edges = [
                    edge for edge in projection.module_edges if edge.target == node and edge.evidence
                ][:10]
                if (
                    distance is not None
                    and distance > 0.7
                    and abstractness is not None
                    and abstractness + score < 0.3
                    and incoming_edges
                ):
                    builder.add(
                        rule_id="ARCH-006",
                        entities=(node,),
                        edges=incoming_edges,
                        facts=(
                            self.fact(
                                "distance_main_sequence", node, distance, "Abstand von der Hauptsequenz"
                            ),
                        ),
                    )

        self.class_metrics(graph, values)
        return StepResult(findings=builder.build(), metrics=self.metrics(values))

    @staticmethod
    def class_metrics(graph: CodeGraph, values: dict[tuple[str, str], float | int | None]) -> None:
        classes = {
            entity.id for entity in graph.entities if entity.kind in {EntityKind.CLASS, EntityKind.INTERFACE}
        }
        edges = [
            edge
            for edge in graph.edges
            if edge.kind in {EdgeKind.USES_TYPE, EdgeKind.INHERITS, EdgeKind.CALLS}
        ]
        methods: dict[str, set[str]] = defaultdict(set)
        by_parent = {}
        for entity in graph.entities:
            if entity.kind is EntityKind.METHOD and entity.parent_id in classes:
                methods[entity.parent_id].add(entity.id)
                by_parent[entity.id] = entity.parent_id
        uses: dict[str, set[str]] = defaultdict(set)
        responds: dict[str, set[str]] = defaultdict(set)
        children: dict[str, set[str]] = defaultdict(set)
        parents: dict[str, set[str]] = defaultdict(set)
        for edge in edges:
            source = by_parent.get(edge.source, edge.source)
            target = by_parent.get(edge.target, edge.target)
            if source in classes and target in classes and source != target:
                uses[source].add(target)
            if edge.kind is EdgeKind.INHERITS and source in classes and target in classes:
                children[target].add(source)
                parents[source].add(target)
            if edge.kind is EdgeKind.CALLS and source in classes:
                responds[source].add(edge.target)
        for ident in sorted(classes):
            frontier = {ident}
            seen = {ident}
            depth = 0
            while frontier:
                frontier = {parent for node in frontier for parent in parents[node]} - seen
                if frontier:
                    depth += 1
                    seen.update(frontier)
            values["ck_wmc", ident] = len(methods[ident])
            values["cbo", ident] = len(uses[ident])
            values["rfc", ident] = len(methods[ident] | responds[ident])
            values["dit", ident] = depth
            values["noc", ident] = len(children[ident])


@register_step
class Propagation(StructureStep):
    id = "analyze.propagation_cost"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    requires = ("model.graph", "model.modules")
    provides = ("metrics/analyze.propagation_cost",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        projection = Projection(
            ctx.inputs.get("model.graph", CodeGraph), ctx.inputs.get("model.modules", ModulePartition)
        )
        values: dict[tuple[str, str], float | int | None] = {}
        levels: tuple[Level, ...] = ("file", "module")
        for level in levels:
            for product in (False, True):
                metric_id = "propagation_cost" + ("_product" if product else "")
                nodes, reach = transitive_closure_bitsets(
                    projection.nodes(level, product), projection.arcs(level, product)
                )
                n = len(nodes)
                values[f"{metric_id}_{level}", REPO] = (
                    sum(bits.bit_count() for bits in reach) / (n * n) if n else None
                )
                values.update(
                    {(metric_id, node): bits.bit_count() / n for node, bits in zip(nodes, reach, strict=True)}
                )
        values["propagation_cost", REPO] = values["propagation_cost_file", REPO]
        return StepResult(metrics=self.metrics(values))


class BlastParams(StepParams):
    minimum_revisions: int = Field(default=3, ge=1)
    finding_threshold: float = Field(default=3.0, ge=0.0)
    top: int = Field(default=5, ge=1)


@register_step
class BlastRadius(StructureStep):
    id = "analyze.blast_radius"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    requires = ("model.graph",)
    optional_requires = ("history.cochange", "model.modules")
    provides = ("metrics/analyze.blast_radius", "findings/analyze.blast_radius")
    Params = BlastParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, BlastParams)
        projection = Projection(ctx.inputs.get("model.graph", CodeGraph))
        cochange = ctx.inputs.maybe("history.cochange", CoChangeTable)
        values: dict[tuple[str, str], float | int | None] = {}
        builder = ctx.findings.for_step(self)
        scores: dict[str, float] = {}
        if cochange is not None:
            for product in (False, True):
                nodes, reach = transitive_closure_bitsets(
                    projection.nodes("file", product), projection.arcs("file", product)
                )
                indices = {node: index for index, node in enumerate(nodes)}
                measured = {
                    node: 0.0 for node in nodes if cochange.revisions.get(node, 0) >= params.minimum_revisions
                }
                for pair in cochange.pairs:
                    a, b = indices.get(pair.a), indices.get(pair.b)
                    if a is None or b is None:
                        continue
                    if pair.a in measured and reach[b] & (1 << a):
                        measured[pair.a] += pair.confidence_ab
                    if pair.b in measured and reach[a] & (1 << b):
                        measured[pair.b] += pair.confidence_ba
                if not product:
                    scores = measured
                metric_id = "expected_blast_radius_product" if product else "expected_blast_radius"
                values.update({(metric_id, file): score for file, score in measured.items()})
                values[metric_id, REPO] = sum(measured.values()) / len(measured) if measured else None
        for file, value in sorted(scores.items(), key=lambda item: (-item[1], item[0]))[: params.top]:
            if value >= params.finding_threshold:
                builder.add(
                    rule_id="EVO-005",
                    entities=(file,),
                    primary_span=projection.files[file].span,
                    facts=(
                        self.fact(
                            "expected_blast_radius", file, value, f"{value:g} erwartete Folgeänderungen"
                        ),
                    ),
                )
        return StepResult(metrics=self.metrics(values), findings=builder.build())


@register_step
class Erosion(StructureStep):
    id = "analyze.erosion"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    requires = ("model.modules",)
    optional_requires = ("model.graph",)
    provides = ("metrics/analyze.erosion", "findings/analyze.erosion")

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        modules = ctx.inputs.get("model.modules", ModulePartition)
        graph = ctx.inputs.maybe("model.graph", CodeGraph)
        builder = ctx.findings.for_step(self)
        groups = defaultdict(list)
        for item in modules.misplaced:
            groups[item.suggested_module].append(item)
        for module, candidates in sorted(groups.items()):
            evidence = tuple(
                graph.entity_index[entry.file_id].span
                for entry in candidates
                if graph is not None and entry.file_id in graph.entity_index
            )
            builder.add(
                rule_id="ARCH-008",
                entities=(module, *(entry.file_id for entry in candidates)),
                occurrences=(span for span in evidence if span is not None),
                anchor=module,
                confidence=min(entry.confidence for entry in candidates),
                candidate=True,
                facts=(self.fact("misplaced_file_count", module, len(candidates), "Verschiebekandidaten"),),
            )
        return StepResult(
            findings=builder.build(),
            metrics=self.metrics({("ami", REPO): modules.ami, ("nmi", REPO): modules.nmi}),
        )
