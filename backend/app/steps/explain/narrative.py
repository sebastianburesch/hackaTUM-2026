"""``explain.narrative`` (BE-24): verdict, dimension reasons, finding texts and the management summary – all from
text blocks (``texts.py``). Every management-summary sentence carries at least one reference [POC:
``management_summary``]: (1) critical dimensions with the responsible metric (or the status of all dimensions),
(2) "Zuerst angehen" with the top 3, (3) the calibration sentence or a scope sentence."""

from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.analysis import Calibration
from app.domain.models.common import Grade, Provenance
from app.domain.models.findings import Finding, FindingList, RankedFingerprints
from app.domain.models.llm import JudgementSet
from app.domain.models.measures import MeasurePlan
from app.domain.models.report import (
    ManagementSummary,
    Narrative,
    NarrativeBundle,
    NarrativeSection,
    Ref,
    RefSentence,
)
from app.domain.models.rules import RuleCatalog
from app.domain.models.scores import DimensionScore, ScoreSet, SubRating
from app.domain.models.timeline import DriftReport
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.explain.texts import dimension_label, fmt_value, grade_label, join, text

CRITICAL_GRADES = frozenset({Grade.D, Grade.E})
BAD_DRIFT = frozenset({"bad", "emerging_bad"})
GOOD_DRIFT = frozenset({"good", "emerging_good"})


def metric_name(rules: RuleCatalog, metric_id: str) -> str:
    metric = rules.metrics.get(metric_id)
    return metric.name if metric else metric_id


def weakest_sub_rating(dim: DimensionScore) -> SubRating | None:
    rated = [s for s in dim.sub_ratings if s.rating is not None]
    return min(rated, key=lambda s: (s.rating, s.metric_id)) if rated else None


def dimension_reason(locale: str, rules: RuleCatalog, dim: DimensionScore) -> str:
    weakest = weakest_sub_rating(dim)
    unit = rules.metrics[weakest.metric_id].unit if weakest and weakest.metric_id in rules.metrics else None
    missing = [metric_name(rules, s.metric_id) for s in dim.sub_ratings if s.rating is None][:3]
    return text(
        locale,
        "dimension",
        name=dimension_label(locale, dim.dimension),
        grade=dim.grade.value if dim.grade else None,
        metric=metric_name(rules, weakest.metric_id) if weakest else None,
        value=fmt_value(weakest.value, unit) if weakest else None,
        missing=join(locale, missing),
        confidence=dim.confidence,
    )


def _dimension_item(locale: str, rules: RuleCatalog, dim: DimensionScore) -> str:
    weakest = weakest_sub_rating(dim)
    grade = dim.grade.value if dim.grade else "–"
    if weakest is None:
        return f"{dimension_label(locale, dim.dimension)} ({grade})"
    return f"{dimension_label(locale, dim.dimension)} ({grade}, {metric_name(rules, weakest.metric_id)})"


def management_summary(
    locale: str,
    rules: RuleCatalog,
    scores: ScoreSet,
    top: list[Finding],
    calibration: Calibration | None,
    findings_total: int,
    stubbed: int,
) -> ManagementSummary:
    rated = [d for d in scores.dimensions if d.grade is not None]
    critical = sorted(
        (d for d in rated if d.grade in CRITICAL_GRADES), key=lambda d: (d.rating, d.dimension.value)
    )
    sentences: list[RefSentence] = []
    if critical:
        refs = tuple(Ref(kind="dimension", id=d.dimension.value) for d in critical) + tuple(
            Ref(kind="metric", id=w.metric_id) for d in critical if (w := weakest_sub_rating(d))
        )
        items = join(locale, [_dimension_item(locale, rules, d) for d in critical])
        sentences.append(
            RefSentence(text=text(locale, "critical", items=items, many=len(critical) > 1), refs=refs)
        )
    elif rated:
        items = join(
            locale, [f"{dimension_label(locale, d.dimension)} {d.grade.value}" for d in rated if d.grade]
        )
        refs = tuple(Ref(kind="dimension", id=d.dimension.value) for d in rated)
        sentences.append(RefSentence(text=text(locale, "status", items=items), refs=refs))
    if top:
        items = "; ".join(f"{i}. {f.title}" for i, f in enumerate(top[:3], start=1))
        refs = tuple(Ref(kind="finding", id=f.fingerprint) for f in top[:3])
        sentences.append(RefSentence(text=text(locale, "first", items=items), refs=refs))
    if calibration is not None and calibration.lift is not None and calibration.precision_at_10 is not None:
        block = "calibration" if calibration.lift >= 1.2 else "calibration_weak"
        sentence = text(locale, block, lift=calibration.lift, precision=calibration.precision_at_10)
        sentences.append(
            RefSentence(text=sentence, refs=(Ref(kind="calibration", id="evolution.calibration"),))
        )
    else:
        sentence = text(
            locale, "scope", findings=findings_total, confidence=scores.overall.confidence, stubbed=stubbed
        )
        sentences.append(RefSentence(text=sentence, refs=(Ref(kind="view", id="view.methodology"),)))
    return ManagementSummary(sentences=tuple(sentences), provenance=Provenance.TEMPLATE)


def verdict(locale: str, scores: ScoreSet, top: list[Finding]) -> str:
    rated = [d for d in scores.dimensions if d.rating is not None]
    weakest = min(rated, key=lambda d: (d.rating, d.dimension.value)) if rated else None
    capped = scores.overall.cap_reason.rsplit(":", 1)[-1] if scores.overall.cap_reason else None
    capped_label = next(
        (dimension_label(locale, d.dimension) for d in scores.dimensions if d.dimension.value == capped), None
    )
    return text(
        locale,
        "verdict",
        grade=scores.overall.grade.value,
        label=grade_label(locale, scores.overall.grade),
        capped=capped_label,
        weakest=dimension_label(locale, weakest.dimension) if weakest else None,
        top=top[0].title if top else None,
    )


class NarrativeParams(StepParams):
    management_top: int = Field(default=3, ge=1)


@register_step
class NarrativeStep(PipelineStep):
    id: ClassVar[str] = "explain.narrative"
    module_id: ClassVar[str] = "be-24"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("scores", "report.top_findings", "findings.ranked_input")
    optional_requires: ClassVar[tuple[str, ...]] = (
        "judge.judgements",
        "evolution.calibration",
        "timeline.drift",
        "report.plan",
    )
    provides: ClassVar[tuple[str, ...]] = ("report.narrative",)
    Params: ClassVar[type[StepParams]] = NarrativeParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, NarrativeParams)
        locale = ctx.run.locale
        scores = ctx.inputs.get("scores", ScoreSet)
        ranked = ctx.inputs.get("report.top_findings", RankedFingerprints)
        findings = ctx.inputs.get("findings.ranked_input", FindingList)
        judgements = ctx.inputs.maybe("judge.judgements", JudgementSet)
        calibration = ctx.inputs.maybe("evolution.calibration", Calibration)
        drift = ctx.inputs.maybe("timeline.drift", DriftReport)
        plan = ctx.inputs.maybe("report.plan", MeasurePlan)
        by_fp = {f.fingerprint: f for f in findings.findings}
        top = [by_fp[fp] for fp in ranked.top if fp in by_fp]

        sections = [
            NarrativeSection(
                id="verdict",
                title=text(locale, "verdict_title"),
                text=verdict(locale, scores, top),
                provenance=Provenance.TEMPLATE,
                refs=(Ref(kind="view", id="view.overview"),),
            )
        ]
        for dim in scores.dimensions:
            sections.append(
                NarrativeSection(
                    id=f"dimension.{dim.dimension.value}",
                    title=dimension_label(locale, dim.dimension),
                    text=dimension_reason(locale, ctx.rules, dim),
                    provenance=Provenance.TEMPLATE,
                    refs=(Ref(kind="dimension", id=dim.dimension.value),),
                )
            )
        if top:
            lines = []
            llm_used = False
            for f in top:
                judgement = judgements.judgements.get(f.fingerprint) if judgements else None
                if judgement is not None and judgement.provenance is Provenance.LLM:
                    llm_used = True
                    lines.append(f"{f.title}: {judgement.text}")
                else:
                    lines.append(f"{f.title}: {f.summary}")
            sections.append(
                NarrativeSection(
                    id="top_findings",
                    title=text(locale, "top_title"),
                    text="\n".join(lines),
                    provenance=Provenance.LLM if llm_used else Provenance.TEMPLATE,
                    refs=tuple(Ref(kind="finding", id=f.fingerprint) for f in top),
                )
            )
        if plan is not None and plan.statement:
            sections.append(
                NarrativeSection(
                    id="plan",
                    title=text(locale, "plan_title"),
                    text=text(locale, "plan", statement=plan.statement),
                    provenance=Provenance.TEMPLATE,
                    refs=tuple(Ref(kind="measure", id=s.measure_id) for s in plan.steps[:3])
                    or (Ref(kind="view", id="view.plan"),),
                )
            )
        if (
            calibration is not None
            and calibration.lift is not None
            and calibration.precision_at_10 is not None
        ):
            block = "calibration" if calibration.lift >= 1.2 else "calibration_weak"
            sections.append(
                NarrativeSection(
                    id="calibration",
                    title=text(locale, "calibration_title"),
                    text=text(locale, block, lift=calibration.lift, precision=calibration.precision_at_10),
                    provenance=Provenance.TEMPLATE,
                    refs=(Ref(kind="calibration", id="evolution.calibration"),),
                )
            )
        if drift is not None and drift.metrics:
            bad = sum(m.status in BAD_DRIFT for m in drift.metrics)
            good = sum(m.status in GOOD_DRIFT for m in drift.metrics)
            sections.append(
                NarrativeSection(
                    id="drift",
                    title=text(locale, "drift_title"),
                    text=text(locale, "drift", bad=bad, good=good),
                    provenance=Provenance.TEMPLATE,
                    refs=(Ref(kind="view", id="view.timeline"),),
                )
            )
        summary = management_summary(
            locale,
            ctx.rules,
            scores,
            top[: params.management_top],
            calibration,
            len(findings.findings),
            len(ctx.run.stubbed_keys),
        )
        bundle = NarrativeBundle(narrative=Narrative(sections=tuple(sections)), management_summary=summary)
        return StepResult(artifacts={"report.narrative": bundle})
