"""``explain.narrative`` (BE-24): verdict, dimension reasons, finding texts and the executive summary.

The executive summary has at most two sentences. With an LLM it is written by the model from the scores and the top
findings (``executive_summary@1``, our own prompt in ``rules/templates/explain/en/``); without an LLM, or when the
answer is invalid, it comes from the text blocks (``texts.py``). The LLM never changes scores or ranking."""

import re
from functools import cache
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.stages import Scope, Stage
from app.domain.models.common import Provenance, Severity
from app.domain.models.findings import Finding, FindingList, RankedFingerprints
from app.domain.models.llm import JudgementSet, LlmRequest
from app.domain.models.report import ExecutiveSummary, Narrative, NarrativeBundle, NarrativeSection, Ref
from app.domain.models.rules import RuleCatalog
from app.domain.models.scores import DimensionScore, ScoreSet, SubRating
from app.domain.models.timeline import DriftReport
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.services import LlmClient
from app.steps.explain.texts import dimension_label, fmt_score, fmt_value, join, text

BAD_DRIFT = frozenset({"bad", "emerging_bad"})
GOOD_DRIFT = frozenset({"good", "emerging_good"})

SUMMARY_TEMPLATE = "executive_summary"
SUMMARY_TEMPLATE_VERSION = "1"
TEMPLATES_DIR = Path(__file__).resolve().parents[3] / "rules" / "templates" / "explain" / "en"
MAX_SUMMARY_SENTENCES = 2
MAX_SUMMARY_CHARS = 360
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")


def metric_name(rules: RuleCatalog, metric_id: str) -> str:
    metric = rules.metrics.get(metric_id)
    return metric.name if metric else metric_id


def weakest_sub_rating(dim: DimensionScore) -> SubRating | None:
    rated = [s for s in dim.sub_ratings if s.rating is not None]
    return min(rated, key=lambda s: (s.rating, s.metric_id)) if rated else None


def dimension_reason(rules: RuleCatalog, dim: DimensionScore) -> str:
    weakest = weakest_sub_rating(dim)
    unit = rules.metrics[weakest.metric_id].unit if weakest and weakest.metric_id in rules.metrics else None
    missing = [metric_name(rules, s.metric_id) for s in dim.sub_ratings if s.rating is None][:3]
    return text(
        "dimension",
        name=dimension_label(dim.dimension),
        score=fmt_score(dim.score),
        metric=metric_name(rules, weakest.metric_id) if weakest else None,
        value=fmt_value(weakest.value, unit) if weakest else None,
        missing=join(missing),
        confidence=dim.confidence,
    )


def verdict(scores: ScoreSet, top: list[Finding]) -> str:
    rated = [d for d in scores.dimensions if d.score is not None]
    weakest = min(rated, key=lambda d: (d.score or 0.0, d.dimension.value)) if rated else None
    return text(
        "verdict",
        score=fmt_score(scores.overall.score),
        weakest=dimension_label(weakest.dimension) if weakest else None,
        top=top[0].title if top else None,
    )


def template_summary(scores: ScoreSet, top: list[Finding]) -> str:
    """Two sentences: the score with the weakest and strongest area, then the most urgent finding."""
    rated = sorted(
        (d for d in scores.dimensions if d.score is not None),
        key=lambda d: (d.score or 0.0, d.dimension.value),
    )
    weakest = rated[0] if rated else None
    strongest = rated[-1] if len(rated) > 1 else None
    first = text(
        "summary_scores",
        score=fmt_score(scores.overall.score),
        weakest=dimension_label(weakest.dimension) if weakest else None,
        weakest_score=fmt_score(weakest.score) if weakest else None,
        strongest=dimension_label(strongest.dimension) if strongest else None,
        strongest_score=fmt_score(strongest.score) if strongest else None,
    )
    second = text("summary_first", title=top[0].title.rstrip(".")) if top else text("summary_none")
    return f"{first} {second}"


# --- LLM summary ----------------------------------------------------------------------------------------------


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SummaryDimension(_Frozen):
    name: str
    score: int | None


class SummaryFinding(_Frozen):
    title: str
    severity: str
    area: str


class SummaryPayload(_Frozen):
    """Request payload ``executive_summary@1``: aggregated facts only, never repository code."""

    instructions: str
    overall_score: int | None
    areas: tuple[SummaryDimension, ...]
    top_findings: tuple[SummaryFinding, ...]
    findings_total: int
    findings_high_or_critical: int


class SummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(description="At most two sentences.")


@cache
def summary_instructions() -> str:
    return (TEMPLATES_DIR / f"{SUMMARY_TEMPLATE}.txt").read_text(encoding="utf-8").strip()


def summary_request(scores: ScoreSet, top: list[Finding], findings: list[Finding]) -> LlmRequest:
    payload = SummaryPayload(
        instructions=summary_instructions(),
        overall_score=fmt_score(scores.overall.score),
        areas=tuple(
            SummaryDimension(name=dimension_label(d.dimension), score=fmt_score(d.score))
            for d in scores.dimensions
        ),
        top_findings=tuple(
            SummaryFinding(title=f.title, severity=f.severity.value, area=dimension_label(f.dimension))
            for f in top
        ),
        findings_total=len(findings),
        findings_high_or_critical=sum(f.severity in (Severity.HIGH, Severity.CRITICAL) for f in findings),
    )
    return LlmRequest(
        purpose="executive_summary",
        template_id=SUMMARY_TEMPLATE,
        template_version=SUMMARY_TEMPLATE_VERSION,
        payload=payload,
        response_schema=SummaryOut,
        max_output_tokens=200,
    )


def valid_summary(value: object) -> str | None:
    """A usable answer: one paragraph, at most two sentences, at most ``MAX_SUMMARY_CHARS`` characters."""
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    if not cleaned or len(cleaned) > MAX_SUMMARY_CHARS or "http" in cleaned.lower():
        return None
    if len(_SENTENCE_END.findall(cleaned)) > MAX_SUMMARY_SENTENCES:
        return None
    return cleaned


def executive_summary(
    llm: LlmClient, scores: ScoreSet, top: list[Finding], findings: list[Finding]
) -> ExecutiveSummary:
    fallback = ExecutiveSummary(text=template_summary(scores, top), provenance=Provenance.TEMPLATE)
    if not llm.enabled:
        return fallback
    response = llm.complete_json(summary_request(scores, top, findings))
    written = valid_summary(response.content.get("summary")) if response is not None else None
    return ExecutiveSummary(text=written, provenance=Provenance.LLM) if written else fallback


class NarrativeParams(StepParams):
    summary_top: int = Field(default=5, ge=1)


@register_step
class NarrativeStep(PipelineStep):
    id: ClassVar[str] = "explain.narrative"
    module_id: ClassVar[str] = "be-24"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "2"
    requires: ClassVar[tuple[str, ...]] = ("scores", "report.top_findings", "findings.ranked_input")
    optional_requires: ClassVar[tuple[str, ...]] = ("judge.judgements", "timeline.drift")
    provides: ClassVar[tuple[str, ...]] = ("report.narrative",)
    Params: ClassVar[type[StepParams]] = NarrativeParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, NarrativeParams)
        scores = ctx.inputs.get("scores", ScoreSet)
        ranked = ctx.inputs.get("report.top_findings", RankedFingerprints)
        findings = ctx.inputs.get("findings.ranked_input", FindingList)
        judgements = ctx.inputs.maybe("judge.judgements", JudgementSet)
        drift = ctx.inputs.maybe("timeline.drift", DriftReport)
        by_fp = {f.fingerprint: f for f in findings.findings}
        top = [by_fp[fp] for fp in ranked.top if fp in by_fp]

        sections = [
            NarrativeSection(
                id="verdict",
                title=text("verdict_title"),
                text=verdict(scores, top),
                provenance=Provenance.TEMPLATE,
                refs=(Ref(kind="view", id="view.overview"),),
            )
        ]
        for dim in scores.dimensions:
            sections.append(
                NarrativeSection(
                    id=f"dimension.{dim.dimension.value}",
                    title=dimension_label(dim.dimension),
                    text=dimension_reason(ctx.rules, dim),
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
                    title=text("top_title"),
                    text="\n".join(lines),
                    provenance=Provenance.LLM if llm_used else Provenance.TEMPLATE,
                    refs=tuple(Ref(kind="finding", id=f.fingerprint) for f in top),
                )
            )
        if drift is not None and drift.metrics:
            bad = sum(m.status in BAD_DRIFT for m in drift.metrics)
            good = sum(m.status in GOOD_DRIFT for m in drift.metrics)
            sections.append(
                NarrativeSection(
                    id="drift",
                    title=text("drift_title"),
                    text=text("drift", bad=bad, good=good),
                    provenance=Provenance.TEMPLATE,
                    refs=(Ref(kind="view", id="view.overview"),),
                )
            )
        summary = executive_summary(ctx.llm, scores, top[: params.summary_top], list(findings.findings))
        bundle = NarrativeBundle(narrative=Narrative(sections=tuple(sections)), summary=summary)
        return StepResult(artifacts={"report.narrative": bundle})
