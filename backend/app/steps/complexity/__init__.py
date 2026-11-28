"""BE-13 complexity profiles, code clones and quality view."""

from app.contracts.stages import Scope, Stage
from app.domain.models.analysis import CloneIndex, NearDuplicateIndex, RiskProfiles
from app.domain.models.findings import FindingList
from app.domain.models.views import EntityRow, QualityComplexityView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.complexity.duplicates import ExactDuplicates, NearDuplicates
from app.steps.complexity.profiles import ComplexityFindings, ComplexityStep, Profile


@register_step
class QualityView(ComplexityStep):
    id = "explain.view.quality_complexity"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    requires = ("complexity.profile",)
    optional_requires = ("duplication.clones", "duplication.near", "findings.ranked_input")
    provides = ("view.quality.complexity",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        risks = ctx.inputs.get("complexity.profile", RiskProfiles)
        exact = ctx.inputs.maybe("duplication.clones", CloneIndex)
        near = ctx.inputs.maybe("duplication.near", NearDuplicateIndex)
        ranked = ctx.inputs.maybe("findings.ranked_input", FindingList)
        findings = ranked.findings if ranked else ()
        rows = tuple(
            EntityRow(
                entity_id=finding.entity_ids[0],
                label=finding.title,
                values={
                    fact.metric_id: float(fact.value)
                    for fact in finding.facts
                    if isinstance(fact.value, (float, int))
                },
                finding_fingerprints=(finding.fingerprint,),
            )
            for finding in findings
            if finding.rule_id.startswith("CPX-") and finding.entity_ids
        )[:10]
        view = QualityComplexityView(
            profiles=risks.profiles,
            worst_functions=rows,
            duplicated_line_share=exact.duplicated_line_share if exact else None,
            near_duplicate_rate=near.rate_per_1000_functions if near else None,
            clone_fingerprints=tuple(
                finding.fingerprint for finding in findings if finding.rule_id == "DUP-001"
            ),
        )
        return StepResult(artifacts={"view.quality.complexity": view})


STEPS: tuple[type[PipelineStep], ...] = (
    Profile,
    ComplexityFindings,
    ExactDuplicates,
    NearDuplicates,
    QualityView,
)
