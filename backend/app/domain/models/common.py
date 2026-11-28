"""Shared base types of the domain model (Abschnitt 11).

All domain models are immutable (``frozen=True``) and strict (``extra="forbid"``). Internally and in
artifacts they serialize in snake_case; the API serializes the *same* models in camelCase via the alias
generator (``model_dump(by_alias=True)``), so there is exactly one set of contract types.
"""

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pydantic.alias_generators import to_camel

PRODUCT_NAME = "RepoMonitor"
"""Working title of the product [OFFEN]. The only place the name is defined (see ADR 0002)."""


class Model(BaseModel):
    """Base class for every contract type (domain models, artifacts, view models, DTOs)."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=False,
        ser_json_bytes="base64",
        val_json_bytes="base64",
    )


NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]
Sha = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
Ratio = Annotated[float, Field(ge=0.0, le=1.0)]


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return _SEVERITY_ORDER[self]


_SEVERITY_ORDER = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}


class Effort(StrEnum):
    S = "S"
    M = "M"
    L = "L"


class Dimension(StrEnum):
    MODULARITY = "modularity"
    ANALYSABILITY = "analysability"
    MODIFIABILITY = "modifiability"
    TESTABILITY = "testability"
    SECURITY = "security"
    KNOWLEDGE = "knowledge"

    @property
    def is_iso25010(self) -> bool:
        """``knowledge`` is not part of ISO/IEC 25010 and is labelled as such in the UI."""
        return self is not Dimension.KNOWLEDGE


class Grade(StrEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    E = "E"


class Tier(StrEnum):
    """Analysis depth available for a file (Abschnitt 1.2, Stufe 2)."""

    UNIVERSAL = "universal"
    BROAD = "broad"
    PRECISE = "precise"

    @property
    def rank(self) -> int:
        return {Tier.UNIVERSAL: 0, Tier.BROAD: 1, Tier.PRECISE: 2}[self]


class Layer(StrEnum):
    PRESENTATION = "presentation"
    APPLICATION = "application"
    DOMAIN = "domain"
    PERSISTENCE = "persistence"
    INFRASTRUCTURE = "infrastructure"
    SHARED = "shared"


class Provenance(StrEnum):
    TEMPLATE = "template"
    LLM = "llm"


class Direction(StrEnum):
    """Whether higher metric values are better (metric catalog ``direction``)."""

    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"
    NEUTRAL = "neutral"


AnalysisKind = Literal["repo", "system"]


class LineSpan(Model):
    """A line range inside one blob. Used inside blob-pure artifacts (``SyntaxFile``), where the path
    and commit are not part of the cached value. Columns are UTF-8 *byte* offsets (Abschnitt 13.2)."""

    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    start_col: int | None = Field(default=None, ge=0)
    end_col: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end_line < self.start_line:
            raise ValueError("end_line must be >= start_line")
        return self


class CodeSpan(Model):
    """A traceable code location (Abschnitt 11.1)."""

    repo: str = ""
    """Repository key; empty in repo analyses, set in system analyses."""
    path: NonEmptyStr
    """Repo-relative POSIX path without leading ``/``."""
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    commit_sha: Sha

    @model_validator(mode="after")
    def _valid(self) -> Self:
        if self.end_line < self.start_line:
            raise ValueError("end_line must be >= start_line")
        if self.path.startswith("/") or "\\" in self.path:
            raise ValueError(f"path must be repo-relative POSIX: {self.path!r}")
        if any(part in ("", ".", "..") for part in self.path.split("/")):
            raise ValueError(f"path contains empty, '.' or '..' segments: {self.path!r}")
        return self

    @classmethod
    def at(cls, path: str, line_span: LineSpan, commit_sha: str, repo: str = "") -> "CodeSpan":
        return cls(
            repo=repo,
            path=path,
            start_line=line_span.start_line,
            end_line=line_span.end_line,
            commit_sha=commit_sha,
        )

    @property
    def sort_key(self) -> tuple[str, str, int, int]:
        return (self.repo, self.path, self.start_line, self.end_line)


class SourceRef(Model):
    """Where a number comes from (step, module, tool and versions)."""

    step_id: NonEmptyStr
    step_version: NonEmptyStr
    module_id: NonEmptyStr
    tool: str | None = None
    tool_version: str | None = None


class CoverageNote(Model):
    """A coverage gap or reduced coverage reported by a step (Abschnitt 2.5)."""

    step_id: NonEmptyStr
    module_id: NonEmptyStr
    status: Literal["reduced", "failed", "not_applicable", "skipped", "stubbed"]
    reason: str
    details: dict[str, str | int | float | bool] = Field(default_factory=dict)


class BinaryArtifact(Model):
    """An artifact that is not JSON (e.g. ``export.metrics_parquet``). Stored as raw bytes in the CAS."""

    media_type: NonEmptyStr
    data: bytes
