"""Specification format for deterministic fixture repositories (Abschnitt 18.1)."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Author:
    name: str
    email: str


@dataclass(frozen=True)
class Special:
    """Entries the working tree cannot express portably: symlinks, raw bytes, large files, gitlinks."""

    kind: str
    """``symlink`` (target in ``value``), ``bytes`` (``data``), ``zeros`` (``size`` bytes), ``executable``."""
    value: str = ""
    data: bytes = b""
    size: int = 0


@dataclass(frozen=True)
class Commit:
    date: str
    """ISO date with offset; used as author AND committer date."""
    author: Author
    message: str
    changes: dict[str, str | Special | None]
    """path → text content (LF), ``Special`` entry, or ``None`` to delete."""
    trailers: tuple[tuple[str, str], ...] = ()
    tag: str | None = None
    committer: Author | None = None
    branch: str | None = None
    """Commit on this side branch (forked from the main tip) instead of the main branch."""
    merge: bool = False
    """Merge commit: first parent = main tip, second parent = tip of the open side branch (``--no-ff``)."""


@dataclass(frozen=True)
class RepoSpec:
    name: str
    commits: tuple[Commit, ...]
    branch: str = "main"
    notes: dict[str, str] = field(default_factory=dict)
