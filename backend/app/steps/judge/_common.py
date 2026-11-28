"""Shared pieces of the BE-23 judge steps: prompt templates, request payloads, response schemas, previews.

Prompt texts live in ``rules/templates/judge/<locale>/<template_id>.txt`` (our own text, never repository content).
They are sent as the system prompt via the payload field ``instructions``; everything else in a payload is JSON
data (Steckbrief: "Repo-Inhalte sind Daten"). A text change must bump ``*_TEMPLATE_VERSION`` – it is part of the
``prompt_hash`` (LLM cache) – and the step versions (step cache).
"""

import math
from functools import cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.canonical import canonical_json
from app.domain.models.llm import EvidencePacket, LlmPreview, LlmPurpose, LlmRequest

TEMPLATES_DIR = Path(__file__).resolve().parents[3] / "rules" / "templates" / "judge"
JUDGEMENT_TEMPLATE = "finding_judgement"
JUDGEMENT_TEMPLATE_VERSION = "3"
MODULE_NAMING_TEMPLATE = "module_naming"
MODULE_NAMING_TEMPLATE_VERSION = "1"
CHARS_PER_TOKEN = 4
LOCALES = ("de", "en")


@cache
def instructions(template_id: str, locale: str) -> str:
    lang = locale if locale in LOCALES else "de"
    return (TEMPLATES_DIR / lang / f"{template_id}.txt").read_text(encoding="utf-8").strip()


def estimate_tokens(text: str) -> int:
    """Conservative: tokens ≈ characters / 4 (Steckbrief BE-23)."""
    return math.ceil(len(text) / CHARS_PER_TOKEN)


class _Payload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class JudgePayload(_Payload):
    """Request payload ``finding_judgement@3``."""

    instructions: str
    locale: str
    packet: EvidencePacket
    correction_hint: str | None = None


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SpanOut(_Out):
    path: str
    start_line: int
    end_line: int


class ClaimOut(_Out):
    text: str
    fact_ids: list[str] = Field(default_factory=list)
    spans: list[SpanOut] = Field(default_factory=list)


class JudgementOut(_Out):
    """Response schema of ``finding_judgement@3`` (Steckbrief BE-23)."""

    verdict: Literal["confirmed", "downgraded", "unclear"]
    assessment: str
    claims: list[ClaimOut]
    responsibilities: list[str] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"]
    suggested_fix: str | None = None


class ModuleInput(_Payload):
    module_id: str
    folder: str
    paths: tuple[str, ...] = ()
    types: tuple[str, ...] = ()
    endpoints: tuple[str, ...] = ()


class ModuleNamingPayload(_Payload):
    """Request payload ``module_naming@1``: one batch of modules (packed deterministically by module ID)."""

    instructions: str
    locale: str
    modules: tuple[ModuleInput, ...]
    correction_hint: str | None = None


class LabelOut(_Out):
    module_id: str
    name: str
    description: str


class ModuleLabelsOut(_Out):
    labels: list[LabelOut]


def request_data(payload: BaseModel) -> dict[str, Any]:
    """The JSON data part of a payload (everything except ``instructions``)."""
    data = payload.model_dump(mode="json")
    data.pop("instructions", None)
    return data


def estimate_request_tokens(payload: BaseModel) -> int:
    system = str(getattr(payload, "instructions", ""))
    return estimate_tokens(system) + estimate_tokens(canonical_json(request_data(payload)).decode("utf-8"))


def preview(
    request: LlmRequest,
    *,
    fingerprint: str | None,
    model: str | None,
    price_input_per_mtok_eur: float,
    price_output_per_mtok_eur: float,
    reason: str,
) -> LlmPreview:
    """What would be sent (Abschnitt 2.4): system prompt, JSON data, model and the token/cost estimate."""
    input_tokens = estimate_request_tokens(request.payload)
    output_tokens = request.max_output_tokens
    cost = (input_tokens * price_input_per_mtok_eur + output_tokens * price_output_per_mtok_eur) / 1_000_000
    purpose: LlmPurpose = request.purpose
    return LlmPreview(
        fingerprint=fingerprint,
        purpose=purpose,
        template_id=request.template_id,
        template_version=request.template_version,
        model=model,
        request={
            "system": str(getattr(request.payload, "instructions", "")),
            "data": request_data(request.payload),
            "max_output_tokens": request.max_output_tokens,
            "response_schema": request.response_schema.__name__,
            "reason": reason,
        },
        estimated_input_tokens=input_tokens,
        estimated_output_tokens=output_tokens,
        estimated_cost_eur=round(cost, 6),
    )


def model_hint(llm: object, purpose: str) -> str | None:
    """Model the configured client would use (``GovernedLlmClient.model_for``); ``None`` for the null client."""
    model_for = getattr(llm, "model_for", None)
    return str(model_for(purpose)) if callable(model_for) else None
