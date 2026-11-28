"""LLM layer contracts (Abschnitt 13.5, BE-23). The LLM sits on top of facts, not instead of them:
it never computes metrics, never ranks, never invents facts."""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.domain.models.common import Model, NonEmptyStr, Provenance
from app.domain.models.findings import Judgement

LlmPurpose = Literal[
    "finding_judgement",
    "executive_summary",
    "comparison_reasoning",
    "action_suggestion",
    "finding_action",
    "module_naming",
]


@dataclass(frozen=True)
class LlmRequest:
    purpose: LlmPurpose
    template_id: str
    template_version: str
    payload: BaseModel
    """``EvidencePacket`` or similar. Repo content only lives in data fields, never in the instruction part."""
    response_schema: type[BaseModel]
    max_output_tokens: int


class LlmResponse(Model):
    content: dict[str, Any]
    """Parsed JSON (validated by BE-23 against the response schema)."""
    provider: NonEmptyStr
    model: NonEmptyStr
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cached: bool = False
    prompt_hash: NonEmptyStr


class EvidenceFact(Model):
    ref: NonEmptyStr
    """Deterministic packet-local ID (``F1``, ``F2``, …)."""
    fact_id: NonEmptyStr
    label: str
    value: float | int | str | bool
    context: dict[str, float | int | str | None] = Field(default_factory=dict)


class EvidenceSnippet(Model):
    ref: NonEmptyStr
    path: NonEmptyStr
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    code: str
    """Numbered lines, max. 60 (±10 context)."""


class EvidencePacket(Model):
    """Closed packet [CA]: contains every fact/snippet it references and nothing beyond."""

    fingerprint: NonEmptyStr
    rule_id: NonEmptyStr
    title: str
    facts: tuple[EvidenceFact, ...]
    snippets: tuple[EvidenceSnippet, ...] = ()
    entities: tuple[str, ...] = ()
    neighbours: tuple[tuple[str, str], ...] = Field(default=(), max_length=8)
    """(entity ID, role)."""
    concerns: tuple[str, ...] = ()
    responsibilities: tuple[str, ...] = ()
    lcom4_components: tuple[tuple[str, ...], ...] = ()


class JudgeCandidates(Model):
    """Artifact ``judge.candidates``: fingerprints selected deterministically (top-K by priority)."""

    fingerprints: tuple[str, ...]


class EvidencePacketSet(Model):
    """Artifact ``judge.packets``."""

    packets: tuple[EvidencePacket, ...]


class LlmRawResult(Model):
    fingerprint: NonEmptyStr
    response: LlmResponse | None
    retried: bool = False


class LlmRawSet(Model):
    """Artifact ``judge.raw``."""

    results: tuple[LlmRawResult, ...]


class JudgementSet(Model):
    """Artifact ``judge.judgements``: validated judgements (LLM) or text-block fallbacks (template)."""

    judgements: dict[str, Judgement]
    """Fingerprint → judgement."""
    rejected: dict[str, str] = Field(default_factory=dict)
    """Fingerprint → rejection reason (after at most one correction attempt)."""


class LlmPreview(Model):
    """What would be sent with the LLM switched off (Abschnitt 2.4)."""

    fingerprint: str | None = None
    purpose: LlmPurpose
    template_id: NonEmptyStr
    template_version: NonEmptyStr
    model: str | None = None
    request: dict[str, Any]
    estimated_input_tokens: int = Field(ge=0)
    estimated_output_tokens: int = Field(ge=0)
    estimated_cost_eur: float = Field(ge=0.0)


class LlmPreviewSet(Model):
    """Artifact ``judge.previews``."""

    previews: tuple[LlmPreview, ...]


class ModuleLabel(Model):
    module_id: NonEmptyStr
    name: NonEmptyStr
    """≤ 4 words."""
    description: str
    provenance: Provenance
    """``template`` = folder-name fallback."""


class ModuleLabels(Model):
    """Artifact ``judge.module_labels``."""

    labels: tuple[ModuleLabel, ...]


class LlmUsageSummary(Model):
    """Part of ``report.meta`` and ``view.llm_usage`` (AI cost counter)."""

    enabled: bool
    provider: str | None = None
    calls: int = Field(default=0, ge=0)
    cached_calls: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_eur: float = Field(default=0.0, ge=0.0)
    rejected: int = Field(default=0, ge=0)
    findings_with_llm_share: float = Field(default=0.0, ge=0.0, le=1.0)
    preview_estimated_cost_eur: float = Field(default=0.0, ge=0.0)
