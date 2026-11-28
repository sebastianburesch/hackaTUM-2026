"""Git history artifacts (Abschnitt 11.5, BE-01, BE-14, BE-15). Authors are pseudonymous (``author:<hash>``);
e-mail addresses are never stored."""

from typing import Self

from pydantic import AwareDatetime, Field, model_validator

from app.domain.models.common import Model, NonEmptyStr, Sha


class RepoHead(Model):
    """Artifact ``repo.head``."""

    sha: Sha
    committer_date: AwareDatetime
    author_date: AwareDatetime
    ref: str | None = None
    """Ref the SHA was resolved from (branch, tag) if any."""
    default_branch: str | None = None
    first_commit_sha: Sha
    first_commit_date: AwareDatetime
    commit_count: int = Field(ge=1)


class Trailer(Model):
    key: NonEmptyStr
    value: str


class FileChange(Model):
    path: NonEmptyStr
    added: int | None = Field(default=None, ge=0)
    """``None`` for binary files."""
    deleted: int | None = Field(default=None, ge=0)
    old_path: str | None = None
    """Rename source (``-M``)."""


class CommitRecord(Model):
    sha: Sha
    parents: tuple[Sha, ...]
    author_id: NonEmptyStr
    author_date: AwareDatetime
    committer_date: AwareDatetime
    subject: str
    trailers: tuple[Trailer, ...] = ()
    files: tuple[FileChange, ...] = ()
    is_bot: bool = False
    is_merge: bool = False
    is_mass_change: bool = False
    is_bugfix: bool = False


class CommitLog(Model):
    """Artifact ``history.commits``: newest first (git order), no merges unless stated."""

    head_sha: Sha
    commits: tuple[CommitRecord, ...]
    includes_merges: bool = False


class AuthorInfo(Model):
    id: NonEmptyStr
    display_name: str
    """Name only as attribute, never the e-mail (Abschnitt 2.5)."""
    first_commit: AwareDatetime
    last_commit: AwareDatetime
    commits: int = Field(ge=0)
    is_bot: bool = False


class AuthorTable(Model):
    """Artifact ``history.authors``."""

    authors: tuple[AuthorInfo, ...]

    @model_validator(mode="after")
    def _no_emails(self) -> Self:
        for author in self.authors:
            if "@" in author.display_name:
                raise ValueError("author display names must not contain e-mail addresses")
        return self


class CoChangePair(Model):
    a: NonEmptyStr
    b: NonEmptyStr
    """Entity IDs with ``a < b``."""
    shared_revisions: int = Field(ge=0)
    degree: float = Field(ge=0.0, le=1.0)
    """Degree of coupling (as code-maat)."""
    support: float = Field(ge=0.0, le=1.0)
    confidence_ab: float = Field(ge=0.0, le=1.0)
    confidence_ba: float = Field(ge=0.0, le=1.0)
    coupling_min: float = Field(ge=0.0, le=1.0)
    """Coupling relative to the less frequently changed side."""

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.a < self.b:
            raise ValueError("CoChangePair requires a < b")
        return self


class CoChangeTable(Model):
    """Artifact ``history.cochange`` (file level; module level optional)."""

    window_days: int = Field(ge=1)
    min_shared_revisions: int = Field(ge=1)
    revisions: dict[str, int]
    """Revisions per file in the window (entity ID → count)."""
    pairs: tuple[CoChangePair, ...]
    module_pairs: tuple[CoChangePair, ...] = ()


class FileAuthorship(Model):
    author_id: NonEmptyStr
    doa_absolute: float
    doa_normalized: float = Field(ge=0.0, le=1.0)
    is_author: bool
    """DOA author (normalized > 0.75 and absolute ≥ 3.293) [VERIFIZIEREN in BE-15]."""
    share: float = Field(ge=0.0, le=1.0)
    """Share of changes to the file."""


class FileOwnership(Model):
    file_id: NonEmptyStr
    authors: tuple[FileAuthorship, ...]


class OwnershipTable(Model):
    """Artifact ``history.ownership``."""

    files: tuple[FileOwnership, ...]
    last_activity: dict[str, AwareDatetime]
    """Author ID → last commit date."""
