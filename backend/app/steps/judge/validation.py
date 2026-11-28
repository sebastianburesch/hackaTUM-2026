"""Validation of LLM answers (``judge.validate``, Steckbrief BE-23). An answer is rejected when

- the schema is violated,
- a claim cites neither a fact nor a span,
- a cited fact is unknown (refs ``F1…`` or real fact IDs of *this* packet only),
- a span lies outside the snippets of the packet,
- a number in the text (``\\d+([.,]\\d+)?``) matches no fact value (rounding tolerance; line numbers of the
  packet's snippets and numbers in the fact labels/title are allowed),
- ``assessment`` is empty or longer than 80 words.

Digits inside identifiers (``F1``, ``ARCH-001``, ``Log4j``) are not numbers in this sense.
"""

import re
from collections.abc import Iterable
from typing import Any

from pydantic import ValidationError

from app.domain.models.common import Provenance
from app.domain.models.findings import Claim, ClaimSpan, Judgement
from app.domain.models.llm import EvidencePacket, LlmResponse
from app.steps.judge._common import JudgementOut

MAX_ASSESSMENT_WORDS = 80
NUMBER = re.compile(r"(?<![\w.,-])\d+(?:[.,]\d+)?(?![\w]|[.,]\d)")


class Rejected(ValueError):
    """Validation failure; the message is the correction hint and the stored rejection reason."""


def numbers_in(text: str) -> list[str]:
    return NUMBER.findall(text)


def allowed_numbers(packet: EvidencePacket) -> set[float]:
    allowed: set[float] = set()

    def add(value: object) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return
        allowed.add(float(value))
        if 0.0 < abs(float(value)) <= 1.0:
            allowed.add(float(value) * 100.0)  # shares/percentiles are quoted as percent

    for fact in packet.facts:
        add(fact.value)
        for value in fact.context.values():
            add(value)
        for text in (fact.label, str(fact.value) if isinstance(fact.value, str) else ""):
            for number in numbers_in(text):
                add(_to_float(number))
    for number in numbers_in(packet.title):
        add(_to_float(number))
    for snippet in packet.snippets:
        allowed.update(float(line) for line in range(snippet.start_line, snippet.end_line + 1))
    return allowed


def _to_float(number: str) -> float:
    return float(number.replace(",", "."))


def _matches(number: str, allowed: Iterable[float]) -> bool:
    value = _to_float(number)
    decimals = len(re.split(r"[.,]", number)[1]) if re.search(r"[.,]", number) else 0
    tolerance = 0.5 * 10 ** (-decimals) + 1e-9
    return any(abs(value - candidate) <= tolerance for candidate in allowed)


def validate_answer(content: dict[str, Any], packet: EvidencePacket) -> JudgementOut:
    """The parsed answer or :class:`Rejected` with a precise reason."""
    try:
        answer = JudgementOut.model_validate(content)
    except ValidationError as error:
        first = error.errors()[0]
        location = ".".join(str(p) for p in first.get("loc", ()))
        raise Rejected(f"schema violated at {location or 'root'}: {first.get('msg', 'invalid')}") from error
    words = len(answer.assessment.split())
    if words == 0:
        raise Rejected("assessment is empty")
    if words > MAX_ASSESSMENT_WORDS:
        raise Rejected(f"assessment has more than {MAX_ASSESSMENT_WORDS} words")
    refs = {f.ref for f in packet.facts} | {f.fact_id for f in packet.facts}
    for index, claim in enumerate(answer.claims, start=1):
        if not claim.text.strip():
            raise Rejected(f"claim {index} has no text")
        if not claim.fact_ids and not claim.spans:
            raise Rejected(f"claim {index} cites neither a fact_id nor a span")
        for cited in claim.fact_ids:
            if cited not in refs:
                raise Rejected(f"claim {index} cites unknown fact id {cited!r}")
        for span in claim.spans:
            if not any(
                s.path == span.path and s.start_line <= span.start_line <= span.end_line <= s.end_line
                for s in packet.snippets
            ):
                raise Rejected(
                    f"claim {index} cites span {span.path}:{span.start_line}-{span.end_line} outside the excerpts"
                )
    allowed = allowed_numbers(packet)
    texts = [answer.assessment, *(c.text for c in answer.claims), answer.suggested_fix or ""]
    for text in texts:
        for number in numbers_in(text):
            if not _matches(number, allowed):
                raise Rejected(f"number {number} in the text matches no fact value")
    return answer


def to_judgement(answer: JudgementOut, packet: EvidencePacket, response: LlmResponse) -> Judgement:
    """Validated answer → ``Judgement`` with real fact IDs (refs ``F1…`` resolved)."""
    by_ref = {f.ref: f.fact_id for f in packet.facts}
    claims = tuple(
        Claim(
            text=c.text.strip(),
            fact_ids=tuple(dict.fromkeys(by_ref.get(fid, fid) for fid in c.fact_ids)),
            spans=tuple(
                ClaimSpan(path=s.path, start_line=s.start_line, end_line=s.end_line) for s in c.spans
            ),
        )
        for c in answer.claims
    )
    return Judgement(
        text=answer.assessment.strip(),
        claims=claims,
        confidence=answer.confidence,
        verdict=answer.verdict,
        responsibilities=tuple(r.strip() for r in answer.responsibilities if r.strip()),
        suggested_fix=answer.suggested_fix.strip() if answer.suggested_fix else None,
        provenance=Provenance.LLM,
        model=response.model,
        prompt_hash=response.prompt_hash,
    )


def template_judgement(text: str) -> Judgement:
    """Text-block fallback (no LLM, rejected answer, budget exhausted)."""
    return Judgement(text=text, confidence="medium", provenance=Provenance.TEMPLATE)
