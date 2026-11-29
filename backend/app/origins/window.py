"""Snapshot window of a snapshot-scope finding and the commits that fit it (needs no git)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.domain.models.findings import Finding
from app.domain.models.history import CommitLog, CommitRecord
from app.domain.models.timeline import SnapshotRef

MAX_CANDIDATES_CONSIDERED = 50


@dataclass(frozen=True)
class Window:
    first_with: SnapshotRef
    """Oldest snapshot of the unbroken run that ends at HEAD."""
    first_finding: Finding
    """The finding as stored at ``first_with`` (its spans carry that snapshot's line numbers)."""
    last_without: SnapshotRef | None
    reintroduced: bool


def find_window(
    snapshots: Sequence[SnapshotRef], finding_at: Callable[[str], Finding | bool | None]
) -> Window | None:
    """``snapshots`` oldest → newest (HEAD last). ``finding_at(sha)`` → the finding, ``False`` when the snapshot's
    findings are stored but do not contain it, ``None`` when that snapshot has no stored findings (skipped).
    ``None`` result: the finding is not stored at HEAD."""
    if not snapshots:
        return None
    head = snapshots[-1]
    current = finding_at(head.sha)
    if not isinstance(current, Finding):
        return None
    first_with, first_finding = head, current
    last_without: SnapshotRef | None = None
    index = len(snapshots) - 2
    while index >= 0:
        snapshot = snapshots[index]
        found = finding_at(snapshot.sha)
        index -= 1
        if found is None or found is True:
            continue
        if not isinstance(found, Finding):
            last_without = snapshot
            break
        first_with, first_finding = snapshot, found
    reintroduced = last_without is not None and any(
        isinstance(finding_at(s.sha), Finding) for s in snapshots[: index + 1]
    )
    return Window(first_with, first_finding, last_without, reintroduced)


def in_window(commit: CommitRecord, window: Window) -> bool:
    after = window.last_without.date if window.last_without else None
    return (
        after is None or commit.committer_date > after
    ) and commit.committer_date <= window.first_with.date


def candidates(log: CommitLog | None, window: Window, paths: set[str]) -> tuple[list[CommitRecord], bool]:
    """Commits inside the window that touch one of ``paths`` (or rename into one), newest first, and whether a
    rename of such a path happened inside the window."""
    if log is None:
        return [], False
    found: list[CommitRecord] = []
    renamed = False
    for commit in log.commits:  # newest first
        if not in_window(commit, window):
            continue
        hit = False
        for change in commit.files:
            if change.path in paths or (change.old_path is not None and change.old_path in paths):
                hit = True
                if change.old_path is not None and change.old_path != change.path:
                    renamed = True
        if hit:
            found.append(commit)
            if len(found) >= MAX_CANDIDATES_CONSIDERED:
                break
    return found, renamed
