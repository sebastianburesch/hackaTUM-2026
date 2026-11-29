"""``judge.validate`` (BE-23): validated LLM judgements or text-block fallbacks for every candidate.

Every raw answer is (re-)validated deterministically (:mod:`app.steps.judge.validation`). Invalid answers – after
the single correction attempt made by ``judge.llm`` – are discarded and recorded in ``rejected`` with the reason;
the finding then keeps its text block (the rule's summary). ``verdict`` is a badge only, never a ranking input.
"""

from typing import ClassVar

from app.contracts.stages import Scope, Stage
from app.domain.models.findings import FindingList, Judgement
from app.domain.models.llm import EvidencePacket, EvidencePacketSet, JudgementSet, LlmRawResult, LlmRawSet
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.judge.validation import Rejected, template_judgement, to_judgement, validate_answer


def decide(
    raw: LlmRawResult | None, packet: EvidencePacket, fallback_text: str
) -> tuple[Judgement, str | None]:
    """(judgement, rejection reason). Shared with the ``judge_finding`` job."""
    if raw is None or raw.response is None:
        return template_judgement(fallback_text), None
    try:
        answer = validate_answer(raw.response.content, packet)
    except Rejected as error:
        reason = f"{error} (after correction attempt)" if raw.retried else str(error)
        return template_judgement(fallback_text), reason
    return to_judgement(answer, packet, raw.response), None


@register_step
class JudgeValidateStep(PipelineStep):
    id: ClassVar[str] = "judge.validate"
    module_id: ClassVar[str] = "be-23"
    stage = Stage.JUDGE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("judge.raw", "judge.packets", "findings.ranked_input")
    provides: ClassVar[tuple[str, ...]] = ("judge.judgements",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        raw = {r.fingerprint: r for r in ctx.inputs.get("judge.raw", LlmRawSet).results}
        findings = {f.fingerprint: f for f in ctx.inputs.get("findings.ranked_input", FindingList).findings}
        judgements: dict[str, Judgement] = {}
        rejected: dict[str, str] = {}
        for packet in ctx.inputs.get("judge.packets", EvidencePacketSet).packets:
            finding = findings.get(packet.fingerprint)
            fallback = (finding.summary if finding and finding.summary else None) or packet.title
            judgement, reason = decide(raw.get(packet.fingerprint), packet, fallback)
            judgements[packet.fingerprint] = judgement
            if reason is not None:
                rejected[packet.fingerprint] = reason
        llm = sum(1 for j in judgements.values() if j.provenance.value == "llm")
        return StepResult(
            artifacts={"judge.judgements": JudgementSet(judgements=judgements, rejected=rejected)},
            message=f"{llm} LLM judgements, {len(rejected)} rejected",
        )
