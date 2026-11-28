"""BE-11 graph structure, coupling and the structure summary."""

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.graph import cyclic_components
from app.domain.models.analysis import StructureSummary
from app.domain.models.graph import CodeGraph, ModulePartition
from app.domain.models.metrics import MetricTable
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


STEPS: tuple[type[PipelineStep], ...] = (
    Cycles,
    Coupling,
    Propagation,
    BlastRadius,
    Erosion,
    Summary,
)
