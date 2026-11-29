"""``explain.view.quality_tests`` (BE-17, FE-05). Static test referencing is never called "Coverage" (2.5)."""

from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.graph import ModulePartition
from app.domain.models.testing import TestSummary
from app.domain.models.views import EntityRow, QualityTestsView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult


class TestsViewParams(StepParams):
    __test__ = False  # not a pytest test class

    max_rows: int = Field(default=500, ge=1)


@register_step
class QualityTestsViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.quality_tests"
    module_id: ClassVar[str] = "be-17"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "2"
    requires: ClassVar[tuple[str, ...]] = ("tests.summary",)
    optional_requires: ClassVar[tuple[str, ...]] = ("model.modules",)
    provides: ClassVar[tuple[str, ...]] = ("view.quality.tests",)
    Params: ClassVar[type[StepParams]] = TestsViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, TestsViewParams)
        summary = ctx.inputs.get("tests.summary", TestSummary)
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        names = {m.id: m.name for m in partition.modules} if partition is not None else {}
        # largest production modules first: the chart shows the modules that matter most at the top
        modules = sorted(
            (m for m in summary.modules if m.production_lines > 0),
            key=lambda m: (-m.production_lines, m.module_id),
        )[: params.max_rows]
        view = QualityTestsView(
            test_ratio=summary.test_ratio,
            coevolution=summary.coevolution,
            static_reference_share=summary.static_reference_share,
            static_reference_2hop_share=summary.static_reference_2hop_share,
            modules=tuple(
                EntityRow(
                    entity_id=m.module_id,
                    label=names.get(m.module_id, m.module_id.removeprefix("module:")),
                    values={
                        "static_reference_share": m.static_reference_share,
                        "test_ratio": m.test_ratio,
                        "production_lines": float(m.production_lines),
                    },
                )
                for m in modules
            ),
        )
        return StepResult(artifacts={"view.quality.tests": view})
