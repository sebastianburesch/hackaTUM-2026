"""BE-22 steps: ``analyze.impact`` (S5), ``explain.plan`` (S7), ``explain.view.plan`` (S7)."""

from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.findings import FindingList
from app.domain.models.measures import MeasureList, MeasurePlan, SimulatorPayload
from app.domain.models.views import PlanView
from app.domain.simulation.measures import EffortInput, effort_points, finding_size, propose
from app.domain.simulation.planner import MAX_PLAN_STEPS, evaluate, plan, rank_findings
from app.domain.simulation.simgraph import SimGraph, build_payload
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import NoParams, PipelineStep, StepParams, StepResult
from app.steps.simulation._common import CONTEXT_INPUTS, build_model
from app.steps.simulation.texts import assumptions_note, measure_texts, plan_texts


@register_step
class ImpactStep(PipelineStep):
    """Simulation per finding and measure: ``impact``, ``effort``, ``priority`` at every finding (the one priority
    function, ``domain.priority``), ``measures.candidates`` and the refactoring simulator payload."""

    id: ClassVar[str] = "analyze.impact"
    module_id: ClassVar[str] = "be-22"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("findings.all", "scores")
    optional_requires: ClassVar[tuple[str, ...]] = ("duplication.near", *CONTEXT_INPUTS)
    provides: ClassVar[tuple[str, ...]] = (
        "findings.ranked_input",
        "measures.candidates",
        "simulator.payload",
    )

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        findings = ctx.inputs.get("findings.all", FindingList).findings
        model = build_model(ctx)
        sim = model.simulator
        proposals = propose(sim.context, findings, model.extra, model.effort, measure_texts(ctx.run.locale))
        measures = evaluate(sim, proposals, findings)
        ranked = rank_findings(
            findings,
            measures,
            lambda f: finding_size(sim.context, f),
            model.effort,
            model.reach,
            model.churn,
        )
        fg = model.filegraph
        payload = (
            build_payload(sim.context.graph, fg.paths, fg.modules)
            if fg is not None and sim.context.graph is not None
            else build_payload_empty()
        )
        return StepResult(
            artifacts={
                "findings.ranked_input": FindingList(findings=tuple(ranked)),
                "measures.candidates": MeasureList(measures=tuple(measures)),
                "simulator.payload": payload,
            }
        )


def build_payload_empty() -> SimulatorPayload:
    return build_payload(SimGraph(0, (), ()), (), ())


class PlanParams(StepParams):
    max_steps: int = Field(default=MAX_PLAN_STEPS, ge=1)


@register_step
class PlanStep(PipelineStep):
    """Greedy plan with re-simulation (best measure → transform → re-evaluate the rest), grade path and the
    impact/effort matrix."""

    id: ClassVar[str] = "explain.plan"
    module_id: ClassVar[str] = "be-22"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("measures.candidates", "scores")
    optional_requires: ClassVar[tuple[str, ...]] = ("findings.ranked_input", *CONTEXT_INPUTS)
    provides: ClassVar[tuple[str, ...]] = ("report.plan",)
    Params: ClassVar[type[StepParams]] = PlanParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, PlanParams)
        measures = ctx.inputs.get("measures.candidates", MeasureList).measures
        ranked = ctx.inputs.maybe("findings.ranked_input", FindingList)
        findings = ranked.findings if ranked else ()
        model = build_model(ctx)
        by_fp = {f.fingerprint: f for f in findings}
        points = {
            m.id: max(
                (
                    effort_points(model.effort, m.type, finding_size(model.simulator.context, by_fp[fp]))
                    for fp in m.finding_fingerprints
                    if fp in by_fp
                ),
                default=effort_points(model.effort, m.type, EffortInput()),
            )
            for m in measures
        }
        result = plan(
            model.simulator, measures, findings, points, plan_texts(ctx.run.locale), params.max_steps
        )
        return StepResult(artifacts={"report.plan": result})


@register_step
class PlanViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.plan"
    module_id: ClassVar[str] = "be-22"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("report.plan",)
    optional_requires: ClassVar[tuple[str, ...]] = ("simulator.payload",)
    provides: ClassVar[tuple[str, ...]] = ("view.plan",)
    Params: ClassVar[type[StepParams]] = NoParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        report = ctx.inputs.get("report.plan", MeasurePlan)
        payload = ctx.inputs.maybe("simulator.payload", SimulatorPayload)
        view = PlanView(
            measures=report.measures,
            steps=report.steps,
            grade_path=report.grade_path,
            statement=report.statement,
            matrix=report.matrix,
            simulator_available=payload is not None and bool(payload.candidates),
            assumptions_note=assumptions_note(ctx.run.locale),
        )
        return StepResult(artifacts={"view.plan": view})
