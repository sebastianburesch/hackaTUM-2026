"""BE-11 graph structure, coupling and architecture insights."""

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.graph import cyclic_components, fan_in_out, pagerank
from app.domain.models.analysis import StructureSummary
from app.domain.models.findings import FindingList
from app.domain.models.graph import CodeGraph, ModulePartition
from app.domain.models.metrics import MetricTable
from app.domain.models.views import (
    ArchitectureInsightsView,
    AreaCell,
    CycleOverview,
    EntityRow,
    FindingCardData,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.structure.cycles import Cycles, cycle_summary
from app.steps.structure.metrics import BlastRadius, Coupling, Erosion, Propagation
from app.steps.structure.projection import Projection, StructureStep


@register_step
class Summary(StructureStep):
    id = "analyze.structure_summary"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    requires = ("model.graph", "model.modules")
    optional_requires = (
        "metrics/analyze.cycles",
        "metrics/analyze.propagation_cost",
        "metrics/analyze.coupling",
        "metrics/analyze.erosion",
        "metrics/analyze.architecture_conformance",
        "metrics.loc",
    )
    provides = ("structure.summary",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        graph = ctx.inputs.get("model.graph", CodeGraph)
        modules = ctx.inputs.get("model.modules", ModulePartition)
        projection = Projection(graph, modules)
        cycles = cycle_summary(projection, "module")
        file_cycles = cycle_summary(projection, "file")
        product = cyclic_components(projection.nodes("module", True), projection.arcs("module", True))
        pc = ctx.inputs.maybe("metrics/analyze.propagation_cost", MetricTable)
        conformity = ctx.inputs.maybe("metrics/analyze.architecture_conformance", MetricTable)
        loc = (
            sum(cycle.code_share or 0 for cycle in cycles) if projection.loc(set(projection.files)) else None
        )
        result = StructureSummary(
            propagation_cost_file=pc.repo_value("propagation_cost_file") if pc else None,
            propagation_cost_module=pc.repo_value("propagation_cost_module") if pc else None,
            propagation_cost_file_product=pc.repo_value("propagation_cost_product_file") if pc else None,
            module_cycle_count=len(cycles),
            module_cycle_count_product=len(product),
            largest_module_cycle=max((len(item.members) for item in cycles), default=0),
            file_cycle_count=len(file_cycles),
            largest_file_cycle=max((len(item.members) for item in file_cycles), default=0),
            code_share_in_module_cycles=loc,
            modularity_q=modules.modularity_q,
            ami=modules.ami,
            cross_module_edge_share=projection.cross_share(),
            conformance=conformity.repo_value("conformance") if conformity else None,
            violation_count=round(conformity.repo_value("layer_violation_imports") or 0) if conformity else 0,
            cycles=(*cycles, *file_cycles),
        )
        return StepResult(artifacts={"structure.summary": result})


@register_step
class Insights(StructureStep):
    id = "explain.view.architecture_insights"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    requires = ("model.graph", "model.modules")
    optional_requires = ("structure.summary", "findings.ranked_input")
    provides = ("view.architecture.insights",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        graph = ctx.inputs.get("model.graph", CodeGraph)
        modules = ctx.inputs.get("model.modules", ModulePartition)
        projection = Projection(graph, modules)
        summary = ctx.inputs.maybe("structure.summary", StructureSummary)
        findings = ctx.inputs.maybe("findings.ranked_input", FindingList)
        findings_list = findings.findings if findings else ()
        by_cycle = {
            tuple(sorted(finding.entity_ids)): finding.fingerprint
            for finding in findings_list
            if finding.rule_id in {"ARCH-001", "ARCH-002"}
        }
        concrete = (
            tuple(cycle for cycle in summary.cycles if cycle.level == "module")
            if summary
            else cycle_summary(projection, "module")
        )
        cycle_groups = [set(cycle.members) for cycle in concrete]
        arcs = projection.arcs("module")
        violation_pairs = {
            (
                modules.assignment.get(edge.source, edge.source),
                modules.assignment.get(edge.target, edge.target),
            )
            for finding in findings_list
            if finding.rule_id in {"ARCH-003", "ARCH-007"}
            for edge_id in finding.edge_ids
            if (edge := graph.edge_index.get(edge_id)) is not None
        }
        cells = tuple(
            AreaCell(
                source=a,
                target=b,
                weight=sum(edge.weight for edge in edges),
                in_cycle=any(a in group and b in group for group in cycle_groups),
                is_violation=(a, b) in violation_pairs,
            )
            for (a, b), edges in sorted(projection.evidence.items())
            if a in projection.module_ids and b in projection.module_ids
        )
        ranks = pagerank(projection.module_ids, arcs)
        dependencies = fan_in_out(projection.module_ids, arcs)
        heavy = tuple(
            EntityRow(
                entity_id=module,
                label=graph.entity_index[module].name,
                values={"pagerank": ranks[module], "fan_in": dependencies[module][0]},
            )
            for module in sorted(
                ranks, key=lambda module: (-ranks[module], -dependencies[module][0], module)
            )[:10]
        )
        cards = tuple(
            FindingCardData(
                fingerprint=item.fingerprint,
                rule_id=item.rule_id,
                title=item.title,
                summary=item.summary,
                dimension=item.dimension,
                severity=item.severity,
                is_candidate=item.is_candidate,
                primary_entity=item.entity_ids[0] if item.entity_ids else None,
                primary_span=item.primary_span,
            )
            for item in findings_list
            if item.rule_id.startswith("ARCH-")
        )[:10]
        output = ArchitectureInsightsView(
            area_matrix=cells,
            heaviest_modules=heavy,
            attention=cards,
            cycles=tuple(
                CycleOverview(
                    members=cycle.members,
                    is_runtime=cycle.is_runtime,
                    finding_fingerprint=by_cycle.get(cycle.members),
                )
                for cycle in concrete
            ),
        )
        return StepResult(artifacts={"view.architecture.insights": output})


STEPS: tuple[type[PipelineStep], ...] = (
    Cycles,
    Coupling,
    Propagation,
    BlastRadius,
    Erosion,
    Summary,
    Insights,
)
