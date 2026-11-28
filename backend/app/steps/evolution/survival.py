"""``analyze.survival`` (BE-14): survival of code lines (Kaplan & Meier 1958, log-rank test after Mantel 1966).

A deterministic hash sample of files is blamed at every timeline snapshot. A line is identified by its origin
(commit, original path, original line). It is *born* at its origin's author date and *dies* in the first
snapshot where it is no longer present (event time = date of that snapshot); lines still alive at HEAD are
right-censored. Lines born and removed between two snapshots are not observed (resolution = snapshot spacing).
The 14/28-day short-lived shares are an industry indicator, not a research result, and are labelled as such."""

from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.survival import (
    KmPoint,
    kaplan_meier,
    logrank_test,
    median_survival,
    restricted_share,
)
from app.domain.determinism import hash_sample
from app.domain.models.analysis import SurvivalCurve, SurvivalCurves, SurvivalPoint
from app.domain.models.history import CommitLog
from app.domain.models.timeline import SnapshotList
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.git import BlameOpts, GitError, GitPort
from app.steps.evolution._common import REPO, metric_table, r6, reduced

LineKey = tuple[str, str, int]


@dataclass
class _Line:
    born: datetime
    last_seen: int


def observe(
    git: GitPort, snapshots: list[tuple[str, datetime]], paths: tuple[str, ...]
) -> dict[LineKey, _Line]:
    lines: dict[LineKey, _Line] = {}
    for index, (sha, _date) in enumerate(snapshots):
        for path in paths:
            try:
                blame = git.blame(sha, path, BlameOpts(ignore_whitespace=True, detect_copies=False))
            except GitError:
                continue  # the file does not exist in this snapshot
            for b in blame:
                key = (b.commit_sha, b.original_path, b.original_line)
                entry = lines.get(key)
                if entry is None:
                    lines[key] = _Line(b.author_date, index)
                else:
                    entry.last_seen = index
    return lines


def durations(
    lines: dict[LineKey, _Line], snapshots: list[tuple[str, datetime]]
) -> list[tuple[datetime, float, bool]]:
    """(birth, duration in days, event) per line; deterministic order."""
    last = len(snapshots) - 1
    result = []
    for key in sorted(lines):
        line = lines[key]
        if line.last_seen == last:
            end, event = snapshots[last][1], False
        else:
            end, event = snapshots[line.last_seen + 1][1], True
        result.append((line.born, max(0.0, (end - line.born).total_seconds() / 86400), event))
    return result


def to_curve(cohort: str, points: list[KmPoint], max_points: int) -> SurvivalCurve:
    step = max(1, len(points) // max_points)
    kept = points[::step]
    if kept[-1] is not points[-1]:
        kept.append(points[-1])
    median = median_survival(points)
    return SurvivalCurve(
        cohort=cohort,
        points=tuple(
            SurvivalPoint(days=int(p.time), survival=r6(p.survival), at_risk=p.at_risk) for p in kept
        ),
        median_days=r6(median) if median is not None else None,
    )


class SurvivalParams(StepParams):
    sample_files: int = Field(default=400, ge=1)
    max_points: int = Field(default=200, ge=2)
    cutoff_date: str = "2025-03-01"
    """Cohort split before/after the AI cutoff (overridden by ``repo.snapshots.cutoff_date``)."""


@register_step
class SurvivalStep(PipelineStep):
    id: ClassVar[str] = "analyze.survival"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.ANALYZE
    scope = Scope.HISTORY
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits", "repo.snapshots")
    provides: ClassVar[tuple[str, ...]] = ("evolution.survival", "metrics/analyze.survival")
    analysis_kinds: ClassVar[frozenset[str]] = frozenset({"repo"})
    Params: ClassVar[type[StepParams]] = SurvivalParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, SurvivalParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        snapshot_list = ctx.inputs.get("repo.snapshots", SnapshotList)
        snapshots = sorted(((s.sha, s.date) for s in snapshot_list.snapshots), key=lambda s: (s[1], s[0]))
        text_paths = {f.path for c in log.commits for f in c.files if f.added is not None}
        sample = hash_sample(text_paths, params.sample_files)
        if ctx.git is None or len(snapshots) < 2:
            empty = SurvivalCurves(curves=(), sample_files=len(sample))
            reason = "no git mirror available" if ctx.git is None else "fewer than two snapshots"
            return StepResult(
                artifacts={"evolution.survival": empty},
                metrics=metric_table(self.id, []),
                coverage=reduced(self, reason),
            )
        lines = observe(ctx.git, snapshots, sample)
        data = durations(lines, snapshots)
        cutoff = datetime.fromisoformat(snapshot_list.cutoff_date or params.cutoff_date).replace(
            tzinfo=snapshots[-1][1].tzinfo
        )
        before = [(d, e) for born, d, e in data if born < cutoff]
        after = [(d, e) for born, d, e in data if born >= cutoff]
        all_curve = kaplan_meier([d for _, d, _ in data], [e for _, _, e in data])
        curves = [to_curve("all", all_curve, params.max_points)]
        label = cutoff.date().isoformat()
        for name, group in ((f"before_{label}", before), (f"after_{label}", after)):
            if group:
                km = kaplan_meier([d for d, _ in group], [e for _, e in group])
                curves.append(to_curve(name, km, params.max_points))
        test = (
            logrank_test(
                [d for d, _ in before], [e for _, e in before], [d for d, _ in after], [e for _, e in after]
            )
            if before and after
            else None
        )
        result = SurvivalCurves(
            curves=tuple(curves),
            logrank_p=r6(test.p) if test else None,
            short_lived_share_14d=r6(restricted_share(all_curve, 14)) if data else None,
            short_lived_share_28d=r6(restricted_share(all_curve, 28)) if data else None,
            sample_files=len(sample),
        )
        rows = [
            ("short_lived_share_14d", REPO, result.short_lived_share_14d),
            ("short_lived_share_28d", REPO, result.short_lived_share_28d),
            ("line_survival_median_days", REPO, curves[0].median_days),
        ]
        return StepResult(artifacts={"evolution.survival": result}, metrics=metric_table(self.id, rows))
