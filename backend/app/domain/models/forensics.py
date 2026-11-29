"""Erosion forensics (CCR-0142): origin, growth and follow-up bug fixes of the erosion findings of a repository.

Built on the finding origins (CCR-0141). Computed on request by ``ForensicsService``, never in the pipeline. No free
text: the UI renders ``claim`` with ``claim_params`` through i18n keys. Temporal association only, never causation.
"""

from typing import Literal

from pydantic import Field

from app.domain.models.common import Model
from app.domain.models.origins import FindingOrigin, OriginCommit

ErosionKind = Literal["module_cycle", "file_cycle", "layer_violation", "api_bypass"]
ClaimLevel = Literal["strong", "moderate", "descriptive", "unknown"]


class GrowthStep(Model):
    snapshot: OriginCommit
    """First analysed snapshot with the new shape."""
    nodes_before: int = Field(ge=0)
    nodes_after: int = Field(ge=0)


class BoundaryFix(Model):
    commit: OriginCommit
    boundary: bool
    """The fix changed files on at least two sides of the erosion."""


class ErosionCost(Model):
    boundary_fixes_after: int = Field(ge=0)
    fixes_after: int = Field(ge=0)
    boundary_fixes_before: int = Field(ge=0)
    fixes_before: int = Field(ge=0)
    exposure_after: float = Field(ge=0.0)
    """File-months of the involved files since the birth."""
    exposure_before: float = Field(ge=0.0)
    rate_after: float = Field(ge=0.0)
    """Boundary fixes per 100 file-months."""
    rate_before: float | None = None
    rate_control: float | None = None
    rr_before: float | None = None
    rr_control: float | None = None
    q_before: float | None = None
    q_control: float | None = None
    boundary_share_after: float = Field(ge=0.0, le=1.0)
    control_files: int = Field(ge=0)


class ErosionObject(Model):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{16}$")
    rule_id: str
    kind: ErosionKind
    nodes: tuple[str, ...]
    current_form: FindingOrigin
    """Birth certificate of exactly this shape (same as in the finding drawer)."""
    lineage: FindingOrigin | None = None
    """Origin of the first earlier shape; ``None`` when it equals ``current_form``."""
    growth: tuple[GrowthStep, ...] = ()
    sides: tuple[tuple[str, ...], ...]
    """File paths per side at HEAD."""
    cost: ErosionCost | None = None
    """``None`` without an exact birth."""
    fixes: tuple[BoundaryFix, ...] = Field(default=(), max_length=100)
    """Bug-fix commits since the birth, newest first."""
    claim: ClaimLevel
    claim_params: dict[str, str | int | float] = Field(default_factory=dict)


class ErosionReport(Model):
    objects: tuple[ErosionObject, ...]
    """Ranked: claim level, boundary fixes, control factor, fingerprint."""
    headline: str | None = None
    """Fingerprint of the first ``strong`` (else ``moderate``) object."""
    skipped: int = Field(default=0, ge=0)
    """Erosion findings not computed here (``MAX_OBJECTS``); available one by one."""
    mirror_missing: bool = False
