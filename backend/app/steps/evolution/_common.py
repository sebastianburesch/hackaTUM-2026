"""Shared helpers of BE-14 (history filtering, rename tracking, module lookup, metric tables).

All functions are pure and deterministic: time windows are relative to the HEAD committer date
(``ctx.clock``), never to the wall clock.
"""

import calendar
import math
import re
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timedelta

from pydantic import Field

from app.domain.canonical import round_half_up
from app.domain.ids import file_id
from app.domain.models.common import CodeSpan, CoverageNote, SourceRef
from app.domain.models.facts import Fact, FactContext
from app.domain.models.graph import ModulePartition
from app.domain.models.history import CommitLog, CommitRecord
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.parse import LocTable
from app.domain.models.testing import TestInventory
from app.pipeline.step import PipelineStep, StepParams

REPO = "repo:"

_TEST_PATH = re.compile(
    r"(^|/)(test|tests|__tests__|spec)/|Tests?\.java$|IT\.java$|\.(spec|test)\.[jt]sx?$|(^|/)test_[^/]*\.py$"
    r"|_test\.(py|go)$|Test\.kt$"
)
"""Test-path heuristic, used only when ``tests.inventory`` is missing (mirrors the BE-17 default patterns)."""

_CONVENTIONAL = re.compile(
    r"^(feat|fix|chore|docs|style|refactor|perf|test|build|ci|revert)(\([^)]*\))?!?: \S"
)
"""Conventional Commits 1.0 subject line (``convcommits``)."""


class HistoryParams(StepParams):
    """Shared history settings (mirror of ``pipeline.yaml#history``; steps only see their own block)."""

    window_days: int = Field(default=365, ge=1)
    max_changeset_size: int = Field(default=30, ge=1)
    """Larger commits do not count for co-change (code-maat default: 30)."""
    exclude_bots: bool = True


def source_of(step: PipelineStep, tool: str | None = None) -> SourceRef:
    return SourceRef(step_id=step.id, step_version=step.version, module_id=step.module_id, tool=tool)


def r6(value: float) -> float:
    return round_half_up(value, 6)


def is_relevant(commit: CommitRecord, params: HistoryParams) -> bool:
    """Merges, mass changes and (by default) bot commits never count as developer activity."""
    if commit.is_merge or commit.is_mass_change:
        return False
    return not (params.exclude_bots and commit.is_bot)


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


def in_window(commit: CommitRecord, start: datetime | None, end: datetime) -> bool:
    date = commit.committer_date
    return (start is None or date > start) and date <= end


def window_commits(
    log: CommitLog, params: HistoryParams, end: datetime, days: int | None
) -> list[CommitRecord]:
    """Relevant commits in ``(end - days, end]`` (``days=None``: the whole history), oldest first."""
    start = end - timedelta(days=days) if days is not None else None
    return [c for c in reversed(log.commits) if is_relevant(c, params) and in_window(c, start, end)]


def module_lookup(partition: ModulePartition | None) -> Callable[[str], str | None]:
    if partition is None:
        return lambda _path: None
    assignment = partition.assignment
    return lambda path: assignment.get(file_id(path))


def month_of(date: datetime) -> str:
    return f"{date.year:04d}-{date.month:02d}"


def quarter_of(date: datetime) -> str:
    return f"{date.year:04d}-Q{(date.month - 1) // 3 + 1}"


def sub_months(date: datetime, months: int) -> datetime:
    """Calendar month arithmetic (day clamped to the target month's length)."""
    total = date.year * 12 + (date.month - 1) - months
    year, month = divmod(total, 12)
    month += 1
    return date.replace(year=year, month=month, day=min(date.day, calendar.monthrange(year, month)[1]))


def quantile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank quantile (deterministic, no interpolation); ``None`` for an empty input."""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(q * len(ordered)) - 1)
    return float(ordered[index])


def code_lines(loc: LocTable | None) -> dict[str, int]:
    return {entry.path: entry.code for entry in loc.files} if loc is not None else {}


def total_lines(loc: LocTable | None) -> dict[str, int]:
    return {e.path: e.code + e.comment + e.blank for e in loc.files} if loc is not None else {}


def test_checker(inventory: TestInventory | None) -> Callable[[str], bool]:
    if inventory is not None:
        paths = {t.path for t in inventory.files}
        return lambda path: path in paths or bool(_TEST_PATH.search(path))
    return lambda path: bool(_TEST_PATH.search(path))


def is_conventional(subject: str) -> bool:
    return bool(_CONVENTIONAL.match(subject))


def file_span(path: str, lines: int | None, commit_sha: str) -> CodeSpan:
    return CodeSpan(path=path, start_line=1, end_line=max(1, lines or 1), commit_sha=commit_sha)


def fact(
    step: PipelineStep,
    metric_id: str,
    entity_id: str,
    value: float | int,
    label: str,
    *,
    unit: str | None = None,
    spans: tuple[CodeSpan, ...] = (),
    context: FactContext | None = None,
) -> Fact:
    return Fact.make(
        metric_id, entity_id, value, label, source_of(step), unit=unit, context=context, spans=spans
    )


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


def pct(value: float) -> str:
    """German percent text for fact labels (``0.42`` → ``42 %``)."""
    return f"{round_half_up(value * 100, 0):.0f} %"
