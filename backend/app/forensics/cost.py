"""Follow-up bug fixes across an erosion, from ``history.commits`` only.

- bug fix = ``is_bugfix and not is_bot and not is_mass_change`` (merges are not in ``history.commits``)
- boundary fix = bug fix that changes files on at least two sides
- ``after`` = (birth, HEAD]; ``before`` = equally long before the birth, at most 24 months
- exposure = file-months of the involved files (only while a file existed); rate = boundary fixes per 100 file-months
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.domain.models.history import CommitLog, CommitRecord

MONTH = timedelta(days=30.4375)
MAX_BEFORE = timedelta(days=730)


@dataclass
class HistoryIndex:
    """One pass over the history: per commit the HEAD paths it touched (renames followed backwards), the first
    appearance and the net line count of every HEAD path."""

    touches: list[tuple[CommitRecord, frozenset[str]]] = field(default_factory=list)
    """Newest first."""
    first_seen: dict[str, datetime] = field(default_factory=dict)
    lines: dict[str, int] = field(default_factory=dict)

    @classmethod
    def build(cls, log: CommitLog | None, head_paths: Iterable[str]) -> "HistoryIndex":
        index = cls()
        if log is None:
            return index
        alias = {p: p for p in head_paths}
        for commit in log.commits:  # newest first
            touched: set[str] = set()
            for change in commit.files:
                head = alias.get(change.path)
                if head is None and change.old_path is not None:
                    head = alias.get(change.old_path)
                if head is None:
                    continue
                touched.add(head)
                index.lines[head] = index.lines.get(head, 0) + (change.added or 0) - (change.deleted or 0)
                if change.old_path and change.old_path != change.path:
                    alias[change.old_path] = head
            for head in touched:
                index.first_seen[head] = commit.committer_date
            index.touches.append((commit, frozenset(touched)))
        return index


def is_fix(commit: CommitRecord) -> bool:
    return commit.is_bugfix and not commit.is_bot and not commit.is_mass_change


@dataclass(frozen=True)
class Counts:
    fixes: int
    boundary_fixes: int
    exposure: float
    touching: int
    boundary_touching: int
    evidence: tuple[tuple[CommitRecord, bool], ...] = ()


def months(paths: Iterable[str], start: datetime, end: datetime, first_seen: dict[str, datetime]) -> float:
    total = 0.0
    for path in paths:
        begin = max(start, first_seen.get(path, start))
        if end > begin:
            total += (end - begin) / MONTH
    return total


def count(
    index: HistoryIndex,
    sides: Sequence[Sequence[str]],
    start: datetime,
    end: datetime,
    *,
    include_start: bool = False,
) -> Counts:
    """Commits with ``start < date <= end`` (or ``start <= date < end`` when ``include_start``)."""
    side_of = {path: i for i, paths in enumerate(sides) for path in paths}
    fixes = boundary = touching = boundary_touching = 0
    evidence: list[tuple[CommitRecord, bool]] = []
    for commit, touched in index.touches:
        date = commit.committer_date
        inside = (start <= date < end) if include_start else (start < date <= end)
        if not inside or commit.is_bot or commit.is_mass_change:
            continue
        hit = {side_of[p] for p in touched if p in side_of}
        if not hit:
            continue
        crosses = len(hit) >= 2
        touching += 1
        boundary_touching += crosses
        if is_fix(commit):
            fixes += 1
            boundary += crosses
            evidence.append((commit, crosses))
    exposure = months((p for paths in sides for p in paths), start, end, index.first_seen)
    return Counts(fixes, boundary, exposure, touching, boundary_touching, tuple(evidence))


def periods(birth: datetime, head: datetime) -> tuple[tuple[datetime, datetime], tuple[datetime, datetime]]:
    """(after, before) as (start, end) pairs."""
    length = min(head - birth, MAX_BEFORE)
    return (birth, head), (birth - length, birth)


def rate(events: int, exposure: float) -> float | None:
    return events / exposure * 100 if exposure > 0 else None
