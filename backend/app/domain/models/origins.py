"""Finding origin ("birth certificate", CCR-0141): when, in which commit and through which PR a finding appeared.

Computed on request by ``OriginService`` (never in the pipeline) from stored snapshot artefacts, ``history.commits``
and – while it exists – the git mirror. No free text: the UI renders ``status``, ``method`` and ``notes`` via i18n.
"""

from typing import Literal

from pydantic import AwareDatetime, Field

from app.domain.models.common import Model, Sha

OriginStatus = Literal["exact", "window", "predates_history", "not_applicable", "unknown"]
OriginMethod = Literal["snapshot_blame", "blame", "snapshot_window", "tool"]
OriginConfidence = Literal["low", "medium", "high"]
OriginNote = Literal[
    "history_derived",
    "mirror_missing",
    "multiple_candidates",
    "mass_change_only",
    "renamed_in_window",
    "last_worsened",
    "reintroduced",
    "no_pr_in_subject",
]


class PullRef(Model):
    number: int = Field(ge=1)
    url: str | None


class OriginCommit(Model):
    sha: Sha
    date: AwareDatetime
    author_id: str
    """Pseudonym (``domain.ids.author_id``) – never an e-mail address."""
    subject: str = Field(max_length=200)
    url: str | None


class FindingOrigin(Model):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{16}$")
    status: OriginStatus
    method: OriginMethod | None = None
    confidence: OriginConfidence | None = None
    commit: OriginCommit | None = None
    """Birth commit (status ``exact``)."""
    window: tuple[OriginCommit | None, OriginCommit] | None = None
    """(last snapshot without the finding, first snapshot with it) – snapshot-scope findings only."""
    candidates: tuple[OriginCommit, ...] = Field(default=(), max_length=5)
    """Status ``window``: commits that fit the window, newest first."""
    merge_commit: OriginCommit | None = None
    """First-parent commit that brought ``commit`` into HEAD's line (the birth commit itself if it is on it)."""
    pr: PullRef | None = None
    notes: tuple[OriginNote, ...] = ()
    """Sorted, unique."""
