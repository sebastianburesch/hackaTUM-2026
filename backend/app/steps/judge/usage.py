"""``explain.view.llm_usage`` (BE-23) [POC]: the AI cost counter of one analysis – tokens, €, cache share,
rejected answers, share of findings with LLM involvement, estimated cost of the previews (FE-11 / methodology).

Euro values of this view are computed from tokens with the client's price table when available
(``GovernedLlmClient.pricing``), otherwise with the step's list price; the authoritative per-call cost is in
``llm_calls`` (admin page ``/admin/llm``). Cache hits cost nothing and report 0 tokens.
"""

from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.common import Provenance
from app.domain.models.findings import FindingList
from app.domain.models.llm import JudgementSet, LlmPreviewSet, LlmRawSet, LlmResponse, LlmUsageSummary
from app.domain.models.views import LlmUsageView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult


class UsageParams(StepParams):
    price_input_per_mtok_eur: float = Field(default=4.0, ge=0.0)
    price_output_per_mtok_eur: float = Field(default=20.0, ge=0.0)


def _cost(ctx: StepContext, response: LlmResponse, params: UsageParams) -> float:
    if response.cached:
        return 0.0
    pricing = getattr(ctx.llm, "pricing", None)
    if callable(pricing):
        price = pricing(response.model)
        cost = getattr(price, "cost", None)
        if callable(cost):
            return float(cost(response.input_tokens, response.output_tokens))
    return (
        response.input_tokens * params.price_input_per_mtok_eur
        + response.output_tokens * params.price_output_per_mtok_eur
    ) / 1_000_000


@register_step
class LlmUsageViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.llm_usage"
    module_id: ClassVar[str] = "be-23"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    optional_requires: ClassVar[tuple[str, ...]] = (
        "judge.previews",
        "judge.judgements",
        "judge.raw",
        "findings.ranked_input",
    )
    provides: ClassVar[tuple[str, ...]] = ("view.llm_usage",)
    Params: ClassVar[type[StepParams]] = UsageParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, UsageParams)
        previews = ctx.inputs.maybe("judge.previews", LlmPreviewSet)
        judgements = ctx.inputs.maybe("judge.judgements", JudgementSet)
        raw = ctx.inputs.maybe("judge.raw", LlmRawSet)
        findings = ctx.inputs.maybe("findings.ranked_input", FindingList)
        responses = [r.response for r in (raw.results if raw else ()) if r.response is not None]
        llm_judgements = {
            fp: j
            for fp, j in (judgements.judgements.items() if judgements else ())
            if j.provenance == Provenance.LLM
        }
        total = len(findings.findings) if findings else len(judgements.judgements) if judgements else 0
        usage = LlmUsageSummary(
            enabled=ctx.llm.enabled,
            provider=ctx.llm.provider,
            calls=len(responses),
            cached_calls=sum(1 for r in responses if r.cached),
            input_tokens=sum(r.input_tokens for r in responses),
            output_tokens=sum(r.output_tokens for r in responses),
            cost_eur=round(sum(_cost(ctx, r, params) for r in responses), 6),
            rejected=len(judgements.rejected) if judgements else 0,
            findings_with_llm_share=round(len(llm_judgements) / total, 6) if total else 0.0,
            preview_estimated_cost_eur=round(sum(p.estimated_cost_eur for p in previews.previews), 6)
            if previews
            else 0.0,
        )
        view = LlmUsageView(
            usage=usage,
            previews=previews.previews if previews else (),
            judgements=dict(sorted(llm_judgements.items())),
        )
        return StepResult(artifacts={"view.llm_usage": view})
