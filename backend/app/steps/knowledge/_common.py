"""Shared helpers of BE-15 (history filtering, rename tracking, change counts, spans, metric tables).

All functions are pure and deterministic. Time windows are relative to the HEAD committer date (``ctx.clock``),
never to the wall clock. Authors only ever appear as pseudonymous IDs (``author:<hash>``, Abschnitt 2.5).
"""

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.domain.canonical import round_half_up
from app.domain.models.common import CodeSpan, CoverageNote, LineSpan, SourceRef
from app.domain.models.facts import Fact
from app.domain.models.graph import ModulePartition
from app.domain.models.history import CommitLog, CommitRecord
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.parse import LocTable
from app.pipeline.context import StepContext
from app.pipeline.step import PipelineStep

REPO = "repo:"


def source_of(step: PipelineStep) -> SourceRef:
    return SourceRef(step_id=step.id, step_version=step.version, module_id=step.module_id)


def r6(value: float) -> float:
    return round_half_up(value, 6)


def pct(value: float) -> str:
    """German percent text for fact labels (``0.42`` → ``42 %``)."""
    return f"{round_half_up(value * 100, 0):.0f} %"


def is_relevant(commit: CommitRecord, exclude_bots: bool, bots: frozenset[str] = frozenset()) -> bool:
    """Merges, mass changes and (by default) bot commits are no developer activity (same filter as BE-14)."""
    if commit.is_merge or commit.is_mass_change:
        return False
    return not (exclude_bots and (commit.is_bot or commit.author_id in bots))


def rename_map(log: CommitLog) -> dict[str, str]:
    """Old path → newest path, following rename chains (``git log -M``) from oldest to newest commit."""
    renames: dict[str, str] = {}
    for commit in reversed(log.commits):
        for change in commit.files:
            if change.old_path and change.old_path != change.path:
                renames[change.old_path] = change.path
    resolved: dict[str, str] = {}
    for old in renames:
        current, seen = old, {old}
        while current in renames and renames[current] not in seen:
            current = renames[current]
            seen.add(current)
        resolved[old] = current
    return resolved


def touched(commit: CommitRecord, renames: dict[str, str]) -> tuple[str, ...]:
    """Sorted, unique canonical paths changed by ``commit``."""
    return tuple(sorted({renames.get(change.path, change.path) for change in commit.files}))


def relevant_commits(
    log: CommitLog,
    exclude_bots: bool,
    end: datetime,
    days: int | None = None,
    bots: frozenset[str] = frozenset(),
) -> list[CommitRecord]:
    """Relevant commits in ``(end - days, end]`` (``days=None``: the whole history), oldest first."""
    start = end - timedelta(days=days) if days is not None else None
    return [
        c
        for c in reversed(log.commits)
        if is_relevant(c, exclude_bots, bots)
        and c.committer_date <= end
        and (start is None or c.committer_date > start)
    ]


@dataclass
class ChangeCounts:
    """Changes per canonical path and author, plus the first (creating) author of each path."""

    changes: dict[str, Counter[str]] = field(default_factory=dict)
    first_author: dict[str, str] = field(default_factory=dict)
    last_activity: dict[str, datetime] = field(default_factory=dict)


def change_counts(commits: Iterable[CommitRecord], renames: dict[str, str]) -> ChangeCounts:
    """``commits`` oldest first. The first relevant commit touching a path counts as its first authorship (FA);
    a file created by a filtered commit (bot, mass change) gets the first developer that changed it."""
    counts = ChangeCounts()
    for commit in commits:
        author = commit.author_id
        previous = counts.last_activity.get(author)
        if previous is None or commit.committer_date > previous:
            counts.last_activity[author] = commit.committer_date
        for path in touched(commit, renames):
            counts.changes.setdefault(path, Counter())[author] += 1
            counts.first_author.setdefault(path, author)
    return counts


def module_lookup(partition: ModulePartition | None) -> Callable[[str], str | None]:
    """``file:<path>`` → ``module:<name>`` (``None`` without partition or for unassigned files)."""
    if partition is None:
        return lambda _fid: None
    assignment = partition.assignment
    return lambda fid: assignment.get(fid)


def line_counts(loc: LocTable | None) -> dict[str, int]:
    return {e.path: e.code + e.comment + e.blank for e in loc.files} if loc is not None else {}


def path_span(ctx: StepContext, path: str, lines: int | None = None) -> CodeSpan:
    """Whole-file span (line 1 … last line; line 1 only when the length is unknown)."""
    return ctx.span(path, LineSpan(start_line=1, end_line=max(1, lines or 1)))


def short_name(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def fact(
    step: PipelineStep,
    metric_id: str,
    entity_id: str,
    value: float | int,
    label: str,
    *,
    unit: str | None = None,
    spans: tuple[CodeSpan, ...] = (),
) -> Fact:
    return Fact.make(metric_id, entity_id, value, label, source_of(step), unit=unit, spans=spans)


def metric_table(step_id: str, rows: Iterable[tuple[str, str, float | None]]) -> MetricTable:
    unique = {(m, e): v for m, e, v in rows}
    return MetricTable(
        step_id=step_id,
        rows=tuple(
            MetricRow(metric_id=m, entity_id=e, value=None if v is None else r6(v))
            for (m, e), v in sorted(unique.items())
        ),
    )


def reduced(step: PipelineStep, reason: str) -> CoverageNote:
    return CoverageNote(step_id=step.id, module_id=step.module_id, status="reduced", reason=reason)
