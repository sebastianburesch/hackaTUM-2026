"""BE-22 step ``analyze.impact`` (S5): expected impact, effort and priority of every finding."""

from typing import ClassVar

from app.contracts.stages import Scope, Stage
from app.domain.models.findings import FindingList
from app.domain.simulation.measures import finding_size, propose
from app.domain.simulation.planner import evaluate, rank_findings
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.simulation._common import CONTEXT_INPUTS, build_model
from app.steps.simulation.texts import measure_texts


@register_step
class ImpactStep(PipelineStep):
    """Simulation per finding: every finding gets the ``impact`` of its best measure, an ``effort`` and the
    ``priority`` of the one priority function (``domain.priority``)."""

    id: ClassVar[str] = "analyze.impact"
    module_id: ClassVar[str] = "be-22"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "2"
    requires: ClassVar[tuple[str, ...]] = ("findings.all", "scores")
    optional_requires: ClassVar[tuple[str, ...]] = CONTEXT_INPUTS
    provides: ClassVar[tuple[str, ...]] = ("findings.ranked_input",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        findings = ctx.inputs.get("findings.all", FindingList).findings
        model = build_model(ctx)
        sim = model.simulator
        proposals = propose(sim.context, findings, model.extra, model.effort, measure_texts())
        measures = evaluate(sim, proposals, findings)
        ranked = rank_findings(
            findings,
            measures,
            lambda f: finding_size(sim.context, f),
            model.effort,
            model.reach,
            model.churn,
        )
        return StepResult(artifacts={"findings.ranked_input": FindingList(findings=tuple(ranked))})
