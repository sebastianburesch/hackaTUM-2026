"""``judge.llm`` (BE-23): one ``finding_judgement@3`` request per packet via ``ctx.llm``.

- ``NullLlmClient`` (default): no calls; a **preview** per candidate (full request, model, estimated tokens/cost).
- Real client: budget per call (≤ ``max_input_tokens_per_call``) and per analysis (``analysis_token_budget``,
  estimate before, real tokens after each call); the client itself guards the daily € budget and caches by
  ``prompt_hash``. An answer failing validation gets **exactly one** correction attempt with the validation error
  as ``correction_hint``; ``judge.validate`` then decides (and falls back to the text block).
- Candidates that are not sent (disabled, too large, budget, provider failure) get a preview, too.

The step only produces judgements; it never reorders findings (Abschnitt 2.4).
"""

from dataclasses import dataclass
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.llm import (
    EvidencePacket,
    EvidencePacketSet,
    LlmPreview,
    LlmPreviewSet,
    LlmRawResult,
    LlmRawSet,
    LlmRequest,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.services import LlmClient, ProgressEvent
from app.steps.judge._common import (
    JUDGEMENT_TEMPLATE,
    JUDGEMENT_TEMPLATE_VERSION,
    JudgementOut,
    JudgePayload,
    estimate_request_tokens,
    instructions,
    model_hint,
    preview,
)
from app.steps.judge.validation import Rejected, validate_answer

DEFAULT_PREVIEW_MODEL = "claude-opus-5-5"


class JudgeLlmParams(StepParams):
    top_k: int = Field(default=10, ge=0)
    max_input_tokens_per_call: int = Field(default=1500, ge=100)
    max_output_tokens: int = Field(default=350, ge=50)
    analysis_token_budget: int = Field(default=25_000, ge=0)
    preview_model: str = DEFAULT_PREVIEW_MODEL
    """Model named in previews when no client is configured."""
    preview_price_input_per_mtok_eur: float = Field(default=4.0, ge=0.0)
    preview_price_output_per_mtok_eur: float = Field(default=20.0, ge=0.0)
    """List price of ``claude-opus-5-5`` (USD per MTok, used as EUR approximation) for preview/cost estimates."""


def judgement_request(
    packet: EvidencePacket, locale: str, max_output_tokens: int, hint: str | None = None
) -> LlmRequest:
    payload = JudgePayload(
        instructions=instructions(JUDGEMENT_TEMPLATE, locale),
        locale=locale,
        packet=packet,
        correction_hint=hint,
    )
    return LlmRequest(
        purpose="finding_judgement",
        template_id=JUDGEMENT_TEMPLATE,
        template_version=JUDGEMENT_TEMPLATE_VERSION,
        payload=payload,
        response_schema=JudgementOut,
        max_output_tokens=max_output_tokens,
    )


@dataclass
class JudgeOutcome:
    raw: LlmRawResult
    preview: LlmPreview | None
    tokens_used: int


def judge_packet(
    llm: LlmClient, packet: EvidencePacket, locale: str, params: JudgeLlmParams, tokens_left: int
) -> JudgeOutcome:
    """One packet: call (plus at most one correction) or preview. Shared with the ``judge_finding`` job."""
    request = judgement_request(packet, locale, params.max_output_tokens)
    estimate = estimate_request_tokens(request.payload)

    def skipped(reason: str) -> JudgeOutcome:
        model = model_hint(llm, request.purpose) or (None if llm.enabled else params.preview_model)
        shown = preview(
            request,
            fingerprint=packet.fingerprint,
            model=model,
            price_input_per_mtok_eur=params.preview_price_input_per_mtok_eur,
            price_output_per_mtok_eur=params.preview_price_output_per_mtok_eur,
            reason=reason,
        )
        return JudgeOutcome(LlmRawResult(fingerprint=packet.fingerprint, response=None), shown, 0)

    if not llm.enabled:
        return skipped("llm_disabled")
    if estimate > params.max_input_tokens_per_call:
        return skipped("packet_too_large")
    if estimate + params.max_output_tokens > tokens_left:
        return skipped("analysis_budget_exhausted")
    first = llm.complete_json(request)
    if first is None:
        return skipped("llm_unavailable")
    used = first.input_tokens + first.output_tokens
    try:
        validate_answer(first.content, packet)
        return JudgeOutcome(LlmRawResult(fingerprint=packet.fingerprint, response=first), None, used)
    except Rejected as error:
        hint = str(error)
    retry_request = judgement_request(packet, locale, params.max_output_tokens, hint)
    retry_estimate = estimate_request_tokens(retry_request.payload) + params.max_output_tokens
    second = llm.complete_json(retry_request) if retry_estimate <= tokens_left - used else None
    if second is not None:
        used += second.input_tokens + second.output_tokens
    final = second or first
    return JudgeOutcome(
        LlmRawResult(fingerprint=packet.fingerprint, response=final, retried=True), None, used
    )


@register_step
class JudgeLlmStep(PipelineStep):
    id: ClassVar[str] = "judge.llm"
    module_id: ClassVar[str] = "be-23"
    stage = Stage.JUDGE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("judge.packets",)
    provides: ClassVar[tuple[str, ...]] = ("judge.raw", "judge.previews")
    Params: ClassVar[type[StepParams]] = JudgeLlmParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, JudgeLlmParams)
        packets = ctx.inputs.get("judge.packets", EvidencePacketSet).packets[: params.top_k]
        results: list[LlmRawResult] = []
        previews: list[LlmPreview] = []
        tokens_left = params.analysis_token_budget
        for packet in packets:
            outcome = judge_packet(ctx.llm, packet, ctx.run.locale, params, tokens_left)
            tokens_left -= outcome.tokens_used
            results.append(outcome.raw)
            if outcome.preview is not None:
                previews.append(outcome.preview)
        answered = [r.response for r in results if r.response is not None]
        if ctx.llm.enabled:
            ctx.progress.emit(
                ProgressEvent(
                    ctx.analysis.id,
                    "llm_usage",
                    {
                        "step": self.id,
                        "calls": len(answered),
                        "cached": sum(1 for r in answered if r.cached),
                        "input_tokens": sum(r.input_tokens for r in answered),
                        "output_tokens": sum(r.output_tokens for r in answered),
                    },
                )
            )
        return StepResult(
            artifacts={
                "judge.raw": LlmRawSet(results=tuple(results)),
                "judge.previews": LlmPreviewSet(previews=tuple(previews)),
            },
            message=f"{len(answered)} answered, {len(previews)} previews",
        )
