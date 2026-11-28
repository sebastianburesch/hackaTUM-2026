"""Findings and judgements (Abschnitt 11.2/11.3)."""

from typing import Literal, Self

from pydantic import Field, model_validator

from app.domain.models.common import CodeSpan, Dimension, Effort, Model, NonEmptyStr, Provenance, Severity
from app.domain.models.facts import Fact
from app.domain.models.measures import MeasureAction
from app.domain.models.scores import GradeImpact

FINGERPRINT_LEN = 16


class FixSuggestion(Model):
    pattern: NonEmptyStr
    """E.g. ``dependency_inversion``, ``extract_class``."""
    text: str
    actions: tuple[MeasureAction, ...] = ()


class ClaimSpan(Model):
    path: NonEmptyStr
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class Claim(Model):
    text: NonEmptyStr
    fact_ids: tuple[str, ...] = ()
    spans: tuple[ClaimSpan, ...] = ()

    @model_validator(mode="after")
    def _cited(self) -> Self:
        if not self.fact_ids and not self.spans:
            raise ValueError("every claim must cite at least one fact id or span")
        return self


class Judgement(Model):
    text: str
    claims: tuple[Claim, ...] = ()
    confidence: Literal["low", "medium", "high"]
    verdict: Literal["confirmed", "downgraded", "unclear"] | None = None
    """[POC] Shown as badge/filter only. It NEVER influences ranking (Abschnitt 2.4, E-03)."""
    responsibilities: tuple[str, ...] = ()
    suggested_fix: str | None = None
    provenance: Provenance
    model: str | None = None
    prompt_hash: str | None = None


class SpanLink(Model):
    span: CodeSpan
    url: str | None
    """Permalink with SHA; ``None`` for hosts without a link provider (button hidden)."""


class FindingLinks(Model):
    primary: str | None = None
    spans: tuple[SpanLink, ...] = ()
    commit: str | None = None


class Finding(Model):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{16}$")
    rule_id: NonEmptyStr
    module_id: NonEmptyStr
    scope: Literal["repo", "system"] = "repo"
    title: NonEmptyStr
    summary: str
    dimension: Dimension
    category: NonEmptyStr
    tags: tuple[str, ...] = ()
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    is_candidate: bool = False
    entity_ids: tuple[str, ...]
    edge_ids: tuple[str, ...] = ()
    primary_span: CodeSpan | None
    facts: tuple[Fact, ...]
    occurrences: tuple[CodeSpan, ...] = ()
    fix: FixSuggestion | None = None
    literature: tuple[str, ...] = ()
    production_weight: float = Field(default=1.0, ge=0.0, le=1.0)
    impact: tuple[GradeImpact, ...] = ()
    effort: Effort | None = None
    priority: float = 0.0
    judgement: Judgement | None = None
    links: FindingLinks = Field(default_factory=FindingLinks)

    @model_validator(mode="after")
    def _traceable(self) -> Self:
        """Abschnitt 2.3: every finding references at least one span (directly or via its facts)."""
        has_span = self.primary_span is not None or bool(self.occurrences) or any(f.spans for f in self.facts)
        if not has_span:
            raise ValueError(f"finding {self.rule_id}/{self.fingerprint} has no code span (traceability)")
        if not self.entity_ids:
            raise ValueError(f"finding {self.rule_id}/{self.fingerprint} references no entity")
        return self

    @property
    def all_spans(self) -> tuple[CodeSpan, ...]:
        spans: list[CodeSpan] = []
        if self.primary_span is not None:
            spans.append(self.primary_span)
        spans.extend(self.occurrences)
        for fact in self.facts:
            spans.extend(fact.spans)
        unique = {(*s.sort_key, s.commit_sha): s for s in spans}
        return tuple(unique[k] for k in sorted(unique))


class FindingList(Model):
    findings: tuple[Finding, ...]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        fps = [f.fingerprint for f in self.findings]
        if len(set(fps)) != len(fps):
            raise ValueError("duplicate fingerprints in FindingList")
        return self


class RankedEntry(Model):
    """One Fix-First entry: findings at the same node are bundled (BE-24)."""

    rank: int = Field(ge=1)
    fingerprint: str
    bundled: tuple[str, ...] = ()
    """Further fingerprints at the same node ("PaymentService: Zyklus + Hub + Hotspot")."""
    priority: float


class RankedFingerprints(Model):
    top: tuple[str, ...]
    """Top-N fingerprints for the overview (default 5)."""
    fix_first: tuple[RankedEntry, ...]
    """Fix-First list (default 10)."""


MAX_SNIPPET_LINES = 80
"""Evidence snippets are stored with at most 80 lines each (Abschnitt 2.6)."""


class Snippet(Model):
    """Stored evidence excerpt so findings stay traceable after the code is gone (Abschnitt 2.3)."""

    repo: str = ""
    path: NonEmptyStr
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    commit_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    language: str | None = None
    content: str

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if self.end_line < self.start_line:
            raise ValueError("end_line must be >= start_line")
        if self.end_line - self.start_line + 1 > MAX_SNIPPET_LINES:
            raise ValueError(f"snippets are limited to {MAX_SNIPPET_LINES} lines")
        return self


class SnippetSet(Model):
    """Artifact ``findings.snippets`` (Backbone ``analyze.findings``): merged evidence spans ±3 lines."""

    snippets: tuple[Snippet, ...]
