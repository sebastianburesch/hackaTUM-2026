"""GitPort – all git read access of the modules goes through here, never through own git calls
(Abschnitt 8.5)."""

from collections.abc import Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol


@dataclass(frozen=True)
class Trailer:
    key: str
    value: str


@dataclass(frozen=True)
class CommitMeta:
    sha: str
    parents: tuple[str, ...]
    author_name: str
    author_email: str
    """Raw e-mail for pseudonymization (``domain.ids.author_id``). NEVER store, log or display it."""
    author_date: datetime
    committer_date: datetime
    subject: str
    trailers: tuple[Trailer, ...] = ()


@dataclass(frozen=True)
class NumstatEntry:
    path: str
    added: int | None
    """``None`` for binary files."""
    deleted: int | None
    old_path: str | None = None


@dataclass(frozen=True)
class CommitRecord:
    meta: CommitMeta
    files: tuple[NumstatEntry, ...]


@dataclass(frozen=True)
class LogSpec:
    since_days: int | None = None
    """Relative to the HEAD date (never the wall clock)."""
    until_days: int | None = None
    paths: tuple[str, ...] = ()
    no_merges: bool = True
    first_parent: bool = False
    numstat: bool = True
    renames: bool = True
    max_count: int | None = None


@dataclass(frozen=True)
class TreeEntry:
    path: str
    blob: str
    mode: str
    size: int
    """``-1`` for gitlinks (submodules – never fetched)."""

    @property
    def is_symlink(self) -> bool:
        return self.mode == "120000"

    @property
    def is_submodule(self) -> bool:
        return self.mode == "160000"


@dataclass(frozen=True)
class BlameOpts:
    ignore_whitespace: bool = True
    detect_copies: bool = True
    line_range: tuple[int, int] | None = None
    ignore_revs: tuple[str, ...] = ()
    """Commits blame looks through (``--ignore-rev``), e.g. mass reformatting commits."""


@dataclass(frozen=True)
class BlameLine:
    line: int
    commit_sha: str
    author_email: str
    author_date: datetime
    original_line: int
    original_path: str


@dataclass(frozen=True)
class NameStatus:
    status: Literal["A", "C", "D", "M", "R", "T", "U", "X"]
    path: str
    old_path: str | None = None
    similarity: int | None = None


@dataclass(frozen=True)
class Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int


class GitError(Exception):
    pass


class GitPort(Protocol):
    def resolve(self, ref: str) -> str:
        """Ref → SHA (``GitError`` if unknown)."""
        ...

    def commit_meta(self, sha: str) -> CommitMeta: ...

    def log(self, head: str, spec: LogSpec) -> Iterator[CommitRecord]: ...

    def ls_tree(self, sha: str) -> Iterator[TreeEntry]: ...

    def read_blob(self, blob: str, max_bytes: int) -> bytes: ...

    def show(self, sha: str, path: str) -> bytes | None: ...

    def blame(self, sha: str, path: str, opts: BlameOpts) -> list[BlameLine]: ...

    def diff_names(self, base: str, head: str) -> list[NameStatus]: ...

    def diff_unified0(self, base: str, head: str, path: str) -> list[Hunk]: ...

    def first_commit_with(self, sha: str, path: str) -> CommitMeta | None: ...

    def ls_remote_head(self, url: str) -> str: ...

    def first_parent_before(self, head: str, before: datetime) -> str | None:
        """Last first-parent commit with committer date < ``before`` (snapshots, presets)."""
        ...

    def tags(self) -> list[tuple[str, str]]:
        """(tag name, peeled commit SHA), sorted by name."""
        ...

    def merged_by(self, head: str, sha: str) -> str | None:
        """First-parent commit of ``head`` that brought ``sha`` into its line (a merge); ``None`` when ``sha`` itself
        is on the first-parent chain (squash, rebase, direct push) or not an ancestor of ``head``."""
        ...


class Worktrees(Protocol):
    """Workspace of one job (Abschnitt 8.4): read-only checkouts per snapshot plus scratch directories."""

    @property
    def mirror(self) -> Path | None: ...

    def checkout(self, sha: str) -> AbstractContextManager[Path]:
        """``git worktree add --detach``, made read-only; removed again when the context exits."""
        ...

    def scratch(self, name: str) -> Path:
        """A fresh, writable directory below ``scratch/`` of the job workspace."""
        ...
