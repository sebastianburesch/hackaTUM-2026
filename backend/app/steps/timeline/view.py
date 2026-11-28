"""``explain.view.timeline`` (BE-25): view model of the timeline page (FE-08)."""

from typing import ClassVar

from app.contracts.stages import Scope, Stage
from app.domain.models.timeline import DriftReport, TimelineSeriesSet
from app.domain.models.views import TimelineView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import NoParams, PipelineStep, StepParams, StepResult


@register_step
class TimelineViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.timeline"
    module_id: ClassVar[str] = "be-25"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("timeline.series",)
    optional_requires: ClassVar[tuple[str, ...]] = ("timeline.drift",)
    analysis_kinds: ClassVar[frozenset[str]] = frozenset({"repo"})
    provides: ClassVar[tuple[str, ...]] = ("view.timeline",)
    Params: ClassVar[type[StepParams]] = NoParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        series = ctx.inputs.get("timeline.series", TimelineSeriesSet)
        drift = ctx.inputs.maybe("timeline.drift", DriftReport)
        cutoff = next((e for e in series.events if e.kind == "cutoff"), None)
        view = TimelineView(
            series=series.series,
            drift=drift.metrics if drift is not None else (),
            module_drift=drift.modules if drift is not None else (),
            api_stability=drift.api_stability if drift is not None else None,
            score_series=next(
                (s for s in series.series if s.metric_id == "score:overall" and s.entity_id == "repo:"), None
            ),
            cutoff_label=cutoff.label if cutoff is not None else None,
        )
        return StepResult(artifacts={"view.timeline": view})
