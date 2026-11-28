"""Process metrics of BE-14: ``analyze.change_amplification``, ``analyze.change_entropy``, ``analyze.rework``
and ``analyze.process`` (monthly series and commit shape [POC: ``commit_shape``])."""

from collections import Counter, defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import combinations
from statistics import median
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.stats import mann_kendall, shannon_entropy
from app.domain.models.analysis import MonthlyProcess, ProcessMetrics
from app.domain.models.graph import ModulePartition
from app.domain.models.history import CommitLog, CommitRecord
from app.domain.models.testing import TestInventory
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.evolution._common import (
    REPO,
    HistoryParams,
    fact,
    file_span,
    is_conventional,
    metric_table,
    module_lookup,
    month_of,
    pct,
    quantile,
    quarter_of,
    r6,
    reduced,
    rename_map,
    test_checker,
    touched,
    window_commits,
)

# --- shared computations -----------------------------------------------------------------------------------


def modules_touched(
    commit: CommitRecord, renames: dict[str, str], module_of: Callable[[str], str | None]
) -> set[str]:
    return {m for p in touched(commit, renames) if (m := module_of(p)) is not None}


def amplification_by_period(
    commits: list[CommitRecord],
    renames: dict[str, str],
    module_of: Callable[[str], str | None],
    period: Callable[[datetime], str],
) -> dict[str, list[int]]:
    """Number of touched modules per commit, grouped by period (commits without a known module are skipped)."""
    result: dict[str, list[int]] = defaultdict(list)
    for commit in commits:
        n = len(modules_touched(commit, renames, module_of))
        if n:
            result[period(commit.committer_date)].append(n)
    return dict(sorted(result.items()))


def entropy_by_month(commits: list[CommitRecord], renames: dict[str, str]) -> dict[str, float | None]:
    """Normalized Shannon entropy of the change distribution over files per month (Hassan 2009)."""
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for commit in commits:
        counts[month_of(commit.committer_date)].update(touched(commit, renames))
    return {m: shannon_entropy(c.values()) for m, c in sorted(counts.items())}


@dataclass
class ReworkTotals:
    added: int = 0
    reworked: int = 0

    @property
    def rate(self) -> float | None:
        return r6(self.reworked / self.added) if self.added else None


@dataclass
class _OpenAddition:
    added_at: datetime
    lines: int


@dataclass
class Rework:
    by_month: dict[str, ReworkTotals]
    by_module: dict[str, ReworkTotals]
    window: ReworkTotals


def rework(
    commits: list[CommitRecord],
    renames: dict[str, str],
    module_of: Callable[[str], str | None],
    days: int,
    window_start: datetime,
) -> Rework:
    """FIFO matching of numstat events per file [POC: ``measures.rework``]: deleted lines consume the oldest
    still-open additions of the same file that are *less than* ``days`` old. Consumed lines are rework and are
    attributed to the month (and module) of their addition. Line identity is approximated by counts."""
    horizon = timedelta(days=days)
    open_adds: dict[str, deque[_OpenAddition]] = defaultdict(deque)
    by_month: dict[str, ReworkTotals] = defaultdict(ReworkTotals)
    by_module: dict[str, ReworkTotals] = defaultdict(ReworkTotals)
    window = ReworkTotals()
    for commit in commits:
        date = commit.committer_date
        for change in commit.files:
            path = renames.get(change.path, change.path)
            module = module_of(path)
            queue = open_adds[path]
            while queue and date - queue[0].added_at >= horizon:
                queue.popleft()
            deleted = change.deleted or 0
            while deleted and queue:
                entry = queue[0]
                take = min(deleted, entry.lines)
                deleted -= take
                entry.lines -= take
                by_month[month_of(entry.added_at)].reworked += take
                if entry.added_at > window_start:
                    window.reworked += take
                    if module:
                        by_module[module].reworked += take
                if entry.lines == 0:
                    queue.popleft()
            added = change.added or 0
            if added:
                queue.append(_OpenAddition(date, added))
                by_month[month_of(date)].added += added
                if date > window_start:
                    window.added += added
                    if module:
                        by_module[module].added += added
    return Rework(dict(sorted(by_month.items())), dict(sorted(by_module.items())), window)


def _median(values: list[float]) -> float | None:
    return r6(float(median(values))) if values else None


# --- steps -------------------------------------------------------------------------------------------------


class AmplificationParams(HistoryParams):
    alpha: float = Field(default=0.05, gt=0.0, lt=1.0)
    """EVO-003 only for a significantly increasing Mann-Kendall trend (p < 0.05)."""
    min_quarters: int = Field(default=4, ge=3)
    top_module_pairs: int = Field(default=10, ge=0)


@register_step
class ChangeAmplificationStep(PipelineStep):
    """Touched modules per commit; median and p90 per quarter; Mann-Kendall trend over the quarterly medians
    (Mann 1945, Kendall 1975); share of cross-module commits [POC: ``cross_module``]."""

    id: ClassVar[str] = "analyze.change_amplification"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.ANALYZE
    scope = Scope.HISTORY
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits", "model.modules")
    provides: ClassVar[tuple[str, ...]] = (
        "metrics/analyze.change_amplification",
        "findings/analyze.change_amplification",
    )
    Params: ClassVar[type[StepParams]] = AmplificationParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, AmplificationParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        module_of = module_lookup(ctx.inputs.get("model.modules", ModulePartition))
        renames = rename_map(log)
        end = ctx.clock.now()
        commits = window_commits(log, params, end, None)
        quarters = amplification_by_period(commits, renames, module_of, quarter_of)
        medians = [float(median(v)) for v in quarters.values()]
        breadth = (
            len(modules_touched(c, renames, module_of))
            for c in window_commits(log, params, end, params.window_days)
        )
        recent = [n for n in breadth if n]
        trend = mann_kendall(medians, params.alpha) if len(medians) >= params.min_quarters else None
        cross = r6(sum(n >= 2 for n in recent) / len(recent)) if recent else None
        rows: list[tuple[str, str, float | None]] = [
            ("change_amplification_median", REPO, _median([float(n) for n in recent])),
            ("change_amplification_p90", REPO, quantile([float(n) for n in recent], 0.9)),
            ("cross_module_commit_share", REPO, cross),
            ("change_amplification_trend", REPO, r6(trend.tau) if trend else None),
        ]
        fb = ctx.findings.for_step(self)
        if trend is not None and trend.trend == "increasing" and trend.p < params.alpha:
            first, last = next(iter(quarters)), next(reversed(quarters))
            # evidence: the files most often touched in the latest quarter (never empty: the quarter exists only
            # because commits there touch known modules)
            hot: Counter[str] = Counter()
            for commit in commits:
                if quarter_of(commit.committer_date) == last:
                    hot.update(p for p in touched(commit, renames) if module_of(p))
            evidence = tuple(
                file_span(p, 1, ctx.commit_sha)
                for p, _ in sorted(hot.items(), key=lambda i: (-i[1], i[0]))[:3]
            )
            label = f"Kendalls τ = {trend.tau:.2f} über {len(medians)} Quartale (p = {trend.p:.3f})"
            facts = (fact(self, "change_amplification_trend", REPO, r6(trend.tau), label, spans=evidence),)
            fb.add(
                rule_id="EVO-003",
                entities=(REPO,),
                facts=facts,
                occurrences=evidence,
                template_vars={
                    "first": first,
                    "last": last,
                    "first_median": medians[0],
                    "last_median": medians[-1],
                    "quarters": len(medians),
                    "p": r6(trend.p),
                    "cross_share": cross,
                },
            )
        coverage = None if quarters else reduced(self, "no commit touches a known module")
        return StepResult(findings=fb.build(), metrics=metric_table(self.id, rows), coverage=coverage)


@register_step
class ChangeEntropyStep(PipelineStep):
    id: ClassVar[str] = "analyze.change_entropy"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.ANALYZE
    scope = Scope.HISTORY
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits",)
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.change_entropy",)
    Params: ClassVar[type[StepParams]] = HistoryParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, HistoryParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        renames = rename_map(log)
        commits = window_commits(log, params, ctx.clock.now(), params.window_days)
        monthly = [v for v in entropy_by_month(commits, renames).values() if v is not None]
        return StepResult(metrics=metric_table(self.id, [("change_entropy", REPO, _median(monthly))]))


class ReworkParams(HistoryParams):
    rework_days: int = Field(default=21, ge=1)
    """[POC: ``measures.rework``] lines rewritten within 21 days."""
    min_rate: float = Field(default=0.3, ge=0.0, le=1.0)
    """heuristic:be-14 – EVO-006 from 30 % rework in a module (see rules/grading/evolution.yaml)."""
    min_added_lines: int = Field(default=200, ge=1)
    max_findings: int = Field(default=3, ge=0)


@register_step
class ReworkStep(PipelineStep):
    id: ClassVar[str] = "analyze.rework"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.ANALYZE
    scope = Scope.HISTORY
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits",)
    optional_requires: ClassVar[tuple[str, ...]] = ("model.modules",)
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.rework", "findings/analyze.rework")
    Params: ClassVar[type[StepParams]] = ReworkParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ReworkParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        module_of = module_lookup(ctx.inputs.maybe("model.modules", ModulePartition))
        end = ctx.clock.now()
        result = rework(
            window_commits(log, params, end, None),
            rename_map(log),
            module_of,
            params.rework_days,
            end - timedelta(days=params.window_days),
        )
        rows: list[tuple[str, str, float | None]] = [("rework_rate", REPO, result.window.rate)]
        rows += [("rework_rate", m, t.rate) for m, t in result.by_module.items()]
        fb = ctx.findings.for_step(self)
        offenders = sorted(
            (
                (m, t)
                for m, t in result.by_module.items()
                if t.added >= params.min_added_lines and (t.rate or 0.0) >= params.min_rate
            ),
            key=lambda item: (-(item[1].rate or 0.0), item[0]),
        )
        for module, totals in offenders[: params.max_findings]:
            rate = totals.rate or 0.0
            facts = (
                fact(
                    self,
                    "rework_rate",
                    module,
                    rate,
                    f"{pct(rate)} der neuen Zeilen innerhalb von {params.rework_days} Tagen umgeschrieben",
                    unit="ratio",
                ),
            )
            fb.add(
                rule_id="EVO-006",
                entities=(module,),
                facts=facts,
                template_vars={
                    "module": module.removeprefix("module:"),
                    "rate": rate,
                    "days": params.rework_days,
                    "added": totals.added,
                    "reworked": totals.reworked,
                },
            )
        return StepResult(findings=fb.build(), metrics=metric_table(self.id, rows))


class ProcessParams(HistoryParams):
    large_commit_lines: int = Field(default=500, ge=1)
    """[POC: ``commit_shape``] very large commits: more than 500 changed lines."""
    rework_days: int = Field(default=21, ge=1)
    top_module_pairs: int = Field(default=10, ge=0)


@register_step
class ProcessStep(PipelineStep):
    id: ClassVar[str] = "analyze.process"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.ANALYZE
    scope = Scope.HISTORY
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "model.modules",
        "tests.inventory",
        "metrics/analyze.rework",
        "metrics/analyze.change_amplification",
        "metrics/analyze.change_entropy",
    )
    provides: ClassVar[tuple[str, ...]] = ("evolution.process",)
    Params: ClassVar[type[StepParams]] = ProcessParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ProcessParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        module_of = module_lookup(partition)
        is_test = test_checker(ctx.inputs.maybe("tests.inventory", TestInventory))
        renames = rename_map(log)
        end = ctx.clock.now()
        commits = window_commits(log, params, end, None)
        amplification = amplification_by_period(commits, renames, module_of, month_of) if partition else {}
        entropy = entropy_by_month(commits, renames)
        rework_months = rework(commits, renames, module_of, params.rework_days, end).by_month
        by_month: dict[str, list[CommitRecord]] = defaultdict(list)
        pair_counts: Counter[tuple[str, str]] = Counter()
        for commit in commits:
            by_month[month_of(commit.committer_date)].append(commit)
            if partition:
                pair_counts.update(combinations(sorted(modules_touched(commit, renames, module_of)), 2))
        months = []
        for month, items in sorted(by_month.items()):
            lines = [float(sum((f.added or 0) + (f.deleted or 0) for f in c.files)) for c in items]
            production = [c for c in items if any(not is_test(f.path) for f in c.files)]
            with_tests = [c for c in production if any(is_test(f.path) for f in c.files)]
            amp = amplification.get(month, [])
            n = len(items)
            months.append(
                MonthlyProcess(
                    month=month,
                    commits=n,
                    change_amplification_median=_median([float(a) for a in amp]),
                    change_amplification_p90=quantile([float(a) for a in amp], 0.9),
                    change_entropy=r6(e) if (e := entropy.get(month)) is not None else None,
                    rework_rate=rework_months[month].rate if month in rework_months else None,
                    cross_module_commit_share=r6(sum(a >= 2 for a in amp) / len(amp)) if amp else None,
                    median_lines_per_commit=_median(lines),
                    median_files_per_commit=_median([float(len(c.files)) for c in items]),
                    large_commit_share=r6(sum(x > params.large_commit_lines for x in lines) / n),
                    production_without_tests_share=(
                        r6(1 - len(with_tests) / len(production)) if production else None
                    ),
                    bugfix_share=r6(sum(c.is_bugfix for c in items) / n),
                    conventional_commit_share=r6(sum(is_conventional(c.subject) for c in items) / n),
                    test_coevolution=r6(len(with_tests) / len(production)) if production else None,
                )
            )
        top_pairs = tuple(
            (a, b, n)
            for (a, b), n in sorted(pair_counts.items(), key=lambda item: (-item[1], item[0]))[
                : params.top_module_pairs
            ]
        )
        return StepResult(
            artifacts={"evolution.process": ProcessMetrics(months=tuple(months), top_module_pairs=top_pairs)}
        )
