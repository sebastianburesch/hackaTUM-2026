"""BE-13 complexity profiles, code clones and the duplication view."""

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.analysis import CloneIndex
from app.domain.models.findings import FindingList
from app.domain.models.views import CloneView, QualityComplexityView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.complexity.duplicates import ExactDuplicates
from app.steps.complexity.profiles import ComplexityFindings, ComplexityStep, Profile


class QualityViewParams(StepParams):
    max_clones: int = Field(default=100, ge=1)


@register_step
class QualityView(ComplexityStep):
    id = "explain.view.quality_complexity"
    version = "2.0.0"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    optional_requires = ("duplication.clones", "findings.ranked_input")
    provides = ("view.quality.complexity",)
    Params = QualityViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, QualityViewParams)
        exact = ctx.inputs.maybe("duplication.clones", CloneIndex)
        ranked = ctx.inputs.maybe("findings.ranked_input", FindingList)
        # DUP-001 findings carry the clone instances as spans: map a clone to its finding via the first instance
        by_span: dict[tuple[str, str, int], str] = {}
        for finding in ranked.findings if ranked else ():
            if finding.rule_id == "DUP-001" and finding.primary_span is not None:
                span = finding.primary_span
                by_span.setdefault((span.repo, span.path, span.start_line), finding.fingerprint)
        clones = sorted(exact.clones if exact else (), key=lambda c: (-c.lines, c.id))
        view = QualityComplexityView(
            duplicated_line_share=exact.duplicated_line_share if exact else None,
            clone_count=len(clones),
            clones=tuple(
                CloneView(
                    id=clone.id,
                    lines=clone.lines,
                    tokens=clone.tokens,
                    instances=clone.instances,
                    finding_fingerprint=next(
                        (
                            fp
                            for span in clone.instances
                            if (fp := by_span.get((span.repo, span.path, span.start_line))) is not None
                        ),
                        None,
                    ),
                )
                for clone in clones[: params.max_clones]
            ),
        )
        return StepResult(artifacts={"view.quality.complexity": view})


STEPS: tuple[type[PipelineStep], ...] = (
    Profile,
    ComplexityFindings,
    ExactDuplicates,
    QualityView,
)
