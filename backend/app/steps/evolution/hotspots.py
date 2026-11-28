"""``analyze.hotspots``, ``analyze.calibration`` and ``explain.view.hotspots`` (BE-14).

Hotspot = change frequency × complexity (Tornhill 2015): ``score = rank_pct(revisions) · rank_pct(complexity)``.
The calibration validates the metric against the repository's own bugfix history [POC]."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import ClassVar, Literal

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.stats import percentile_ranks, spearman
from app.domain.ids import file_id, path_of
from app.domain.models.analysis import Calibration, Hotspot, HotspotTable
from app.domain.models.history import CommitLog
from app.domain.models.parse import FunctionComplexityTable, LocTable, UniversalIndex
from app.domain.models.testing import TestInventory
from app.domain.models.views import HotspotsView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.evolution._common import (
    REPO,
    HistoryParams,
    code_lines,
    fact,
    file_span,
    metric_table,
    pct,
    r6,
    reduced,
    rename_map,
    sub_months,
    total_lines,
    touched,
    window_commits,
)

ComplexityMetric = Literal["ccn_sum", "nloc", "indent_complexity"]


@dataclass(frozen=True)
class FileComplexity:
    value: float
    metric: ComplexityMetric


def file_complexity(
    functions: FunctionComplexityTable | None, loc: LocTable | None, universal: UniversalIndex | None
) -> dict[str, FileComplexity]:
    """Complexity per file: sum of cyclomatic complexity (lizard); fallback code lines; fallback indentation
    complexity (tier ``universal``). The best available source wins per file."""
    result: dict[str, FileComplexity] = {}
    if universal is not None:
        for u in universal.files:
            result[u.path] = FileComplexity(float(u.indent_complexity_sum), "indent_complexity")
    if loc is not None:
        for entry in loc.files:
            if entry.code > 0:
                result[entry.path] = FileComplexity(float(entry.code), "nloc")
    if functions is not None:
        ccn: Counter[str] = Counter()
        for fn in functions.functions:
            ccn[fn.path] += fn.ccn
        for path, value in ccn.items():
            result[path] = FileComplexity(float(value), "ccn_sum")
    return result


def revision_counts(
    log: CommitLog, params: HistoryParams, end: datetime, start: datetime
) -> tuple[Counter[str], Counter[str]]:
    """Revisions and churned lines (added + deleted) per canonical path in ``(start, end]``."""
    renames = rename_map(log)
    revisions: Counter[str] = Counter()
    churn: Counter[str] = Counter()
    days = max(1, (end - start).days)
    for commit in window_commits(log, params, end, days):
        revisions.update(touched(commit, renames))
        for change in commit.files:
            churn[renames.get(change.path, change.path)] += (change.added or 0) + (change.deleted or 0)
    return revisions, churn


def score_files(
    revisions: Counter[str], complexity: dict[str, FileComplexity]
) -> dict[str, tuple[float, float, float]]:
    """``path → (score, rank_pct(revisions), rank_pct(complexity))`` for changed files with known complexity."""
    paths = sorted(p for p in revisions if p in complexity and revisions[p] > 0)
    rev_pct = percentile_ranks([float(revisions[p]) for p in paths])
    cx_pct = percentile_ranks([complexity[p].value for p in paths])
    return {p: (r6(r * c), r, c) for p, r, c in zip(paths, rev_pct, cx_pct, strict=True)}


def ranked(scored: dict[str, tuple[float, float, float]], revisions: Counter[str]) -> list[str]:
    return sorted(scored, key=lambda p: (-scored[p][0], -revisions[p], p))


def _test_lookup(inventory: TestInventory | None) -> Callable[[str], bool | None]:
    if inventory is None:
        return lambda _p: None
    referenced: set[str] = set()
    for test in inventory.files:
        referenced.update(path_of(ref) or ref for ref in test.referenced_files)
    return lambda path: path in referenced


def pareto(revisions: Counter[str], lines: dict[str, int], target: float) -> tuple[float, float] | None:
    """Smallest set of files (most changed first) that attracts ``target`` of all changes → (code share,
    change share): "x % des Codes ziehen y % der Änderungen an" (Tornhill 2015)."""
    paths = [p for p in revisions if p in lines]
    total_changes = sum(revisions[p] for p in paths)
    total_code = sum(lines.values())
    if not paths or total_changes == 0 or total_code == 0:
        return None
    paths.sort(key=lambda p: (-revisions[p], p))
    changes = code = 0
    for path in paths:
        changes += revisions[path]
        code += lines[path]
        if changes / total_changes >= target:
            break
    return r6(min(1.0, code / total_code)), r6(changes / total_changes)


def pareto_statement(table: HotspotTable) -> str | None:
    if table.pareto_code_share is None or table.pareto_change_share is None:
        return None
    return (
        f"{pct(table.pareto_code_share)} des Codes ziehen {pct(table.pareto_change_share)} "
        f"der Änderungen der letzten {table.window_days} Tage an."
    )


class HotspotParams(HistoryParams):
    min_revisions: int = Field(default=5, ge=1)
    """[MVP] candidates need ≥ 5 changes and must lie in the upper quarter of both ranks."""
    candidate_quantile: float = Field(default=0.75, ge=0.0, le=1.0)
    max_findings: int = Field(default=5, ge=0)
    max_rows: int = Field(default=1000, ge=1)
    pareto_change_share: float = Field(default=0.8, gt=0.0, le=1.0)


@register_step
class HotspotsStep(PipelineStep):
    id: ClassVar[str] = "analyze.hotspots"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "complexity.functions",
        "metrics.loc",
        "universal.files",
        "tests.inventory",
        "model.modules",
    )
    provides: ClassVar[tuple[str, ...]] = (
        "evolution.hotspots",
        "metrics/analyze.hotspots",
        "findings/analyze.hotspots",
    )
    Params: ClassVar[type[StepParams]] = HotspotParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, HotspotParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        loc = ctx.inputs.maybe("metrics.loc", LocTable)
        complexity = file_complexity(
            ctx.inputs.maybe("complexity.functions", FunctionComplexityTable),
            loc,
            ctx.inputs.maybe("universal.files", UniversalIndex),
        )
        has_tests = _test_lookup(ctx.inputs.maybe("tests.inventory", TestInventory))
        end = ctx.clock.now()
        revisions, churn = revision_counts(log, params, end, end - timedelta(days=params.window_days))
        code = code_lines(loc)
        scored = score_files(revisions, complexity)
        hotspots: list[Hotspot] = []
        for rank, path in enumerate(ranked(scored, revisions)[: params.max_rows], start=1):
            score, rev_pct, cx_pct = scored[path]
            lines = code.get(path)
            hotspots.append(
                Hotspot(
                    file_id=file_id(path),
                    revisions=revisions[path],
                    complexity=complexity[path].value,
                    complexity_metric=complexity[path].metric,
                    hotspot_score=score,
                    rank=rank,
                    relative_churn=r6(churn[path] / lines) if lines else None,
                    is_candidate=revisions[path] >= params.min_revisions
                    and rev_pct >= params.candidate_quantile
                    and cx_pct >= params.candidate_quantile,
                    has_tests=has_tests(path),
                )
            )
        sizes = code or {p: int(c.value) for p, c in complexity.items()}
        shares = pareto(revisions, sizes, params.pareto_change_share)
        table = HotspotTable(
            window_days=params.window_days,
            hotspots=tuple(hotspots),
            pareto_code_share=shares[0] if shares else None,
            pareto_change_share=shares[1] if shares else None,
        )
        rows: list[tuple[str, str, float | None]] = []
        for h in hotspots:
            rows += [
                ("revisions_12m", h.file_id, float(h.revisions)),
                ("hotspot_score", h.file_id, h.hotspot_score),
                ("relative_churn", h.file_id, h.relative_churn),
            ]
        rows += [
            ("hotspot_candidates", REPO, float(sum(h.is_candidate for h in hotspots))),
            ("pareto_code_share", REPO, table.pareto_code_share),
        ]
        fb = ctx.findings.for_step(self)
        lengths = total_lines(loc)
        for h in [h for h in hotspots if h.is_candidate][: params.max_findings]:
            path = h.file_id.removeprefix("file:")
            span = file_span(path, lengths.get(path), ctx.commit_sha)
            facts = (
                fact(
                    self,
                    "revisions_12m",
                    h.file_id,
                    h.revisions,
                    f"{h.revisions} Änderungen im Fenster",
                    unit="commits",
                    spans=(span,),
                ),
                fact(
                    self,
                    "hotspot_score",
                    h.file_id,
                    h.hotspot_score,
                    f"Hotspot-Rang {h.rank} von {len(hotspots)}",
                    unit="ratio",
                    spans=(span,),
                ),
            )
            variables = {
                "name": path.rsplit("/", 1)[-1],
                "path": path,
                "revisions": h.revisions,
                "complexity": h.complexity,
                "rank": h.rank,
            }
            fb.add(
                rule_id="EVO-001",
                entities=(h.file_id,),
                facts=facts,
                template_vars=variables,
                primary_span=span,
            )
            if h.has_tests is False:
                fb.add(
                    rule_id="TST-003",
                    entities=(h.file_id,),
                    facts=facts,
                    template_vars=variables,
                    primary_span=span,
                )
        coverage = None
        if not complexity:
            coverage = reduced(
                self, "no complexity input (complexity.functions, metrics.loc, universal.files)"
            )
        return StepResult(
            artifacts={"evolution.hotspots": table},
            findings=fb.build(),
            metrics=metric_table(self.id, rows),
            coverage=coverage,
        )


class CalibrationParams(HistoryParams):
    calibration_months: int = Field(default=6, ge=1)
    """Test window: the last 6 months before HEAD [POC]."""
    train_months: int = Field(default=12, ge=1)
    """Training window: 12 months up to HEAD − ``calibration_months``."""
    top_k: int = Field(default=10, ge=1)


@register_step
class CalibrationStep(PipelineStep):
    """Hotspot score in the training window vs. bugfix commits per file in the test window: Spearman ρ,
    Precision@10, base rate and lift. Complexity is the HEAD complexity (the only one available at stage 5);
    this slightly favours the hotspot metric and is documented in the methodology."""

    id: ClassVar[str] = "analyze.calibration"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits",)
    optional_requires: ClassVar[tuple[str, ...]] = ("complexity.functions", "metrics.loc")
    provides: ClassVar[tuple[str, ...]] = ("evolution.calibration", "metrics/analyze.calibration")
    Params: ClassVar[type[StepParams]] = CalibrationParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, CalibrationParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        complexity = file_complexity(
            ctx.inputs.maybe("complexity.functions", FunctionComplexityTable),
            ctx.inputs.maybe("metrics.loc", LocTable),
            None,
        )
        head = ctx.clock.now()
        split = sub_months(head, params.calibration_months)
        train_start = sub_months(split, params.train_months)
        revisions, _ = revision_counts(log, params, split, train_start)
        scored = score_files(revisions, complexity)
        renames = rename_map(log)
        bugfixes: Counter[str] = Counter()
        fix_commits = 0
        for commit in window_commits(log, params, head, (head - split).days):
            if commit.is_bugfix:
                fix_commits += 1
                bugfixes.update(touched(commit, renames))
        order = ranked(scored, revisions)
        rho = spearman([scored[p][0] for p in order], [float(bugfixes[p]) for p in order]) if order else None
        top = order[: params.top_k]
        precision = r6(sum(bugfixes[p] > 0 for p in top) / len(top)) if top else None
        base_rate = r6(sum(bugfixes[p] > 0 for p in order) / len(order)) if order else None
        lift = r6(precision / base_rate) if precision is not None and base_rate else None
        calibration = Calibration(
            train_window=(train_start, split),
            test_window=(split, head),
            spearman_rho=r6(rho[0]) if rho else None,
            spearman_p=r6(rho[1]) if rho else None,
            precision_at_10=precision,
            base_rate=base_rate,
            lift=lift,
            files_considered=len(order),
            bugfix_commits_in_test_window=fix_commits,
        )
        rows = [
            ("calibration_spearman_rho", REPO, calibration.spearman_rho),
            ("calibration_precision_at_10", REPO, precision),
            ("calibration_lift", REPO, lift),
        ]
        coverage = (
            None if order else reduced(self, "no changed files with known complexity in the training window")
        )
        return StepResult(
            artifacts={"evolution.calibration": calibration},
            metrics=metric_table(self.id, rows),
            coverage=coverage,
        )


class HotspotViewParams(StepParams):
    max_rows: int = Field(default=100, ge=1)


@register_step
class HotspotsViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.hotspots"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("evolution.hotspots",)
    optional_requires: ClassVar[tuple[str, ...]] = ("evolution.calibration",)
    provides: ClassVar[tuple[str, ...]] = ("view.hotspots",)
    Params: ClassVar[type[StepParams]] = HotspotViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, HotspotViewParams)
        table = ctx.inputs.get("evolution.hotspots", HotspotTable)
        view = HotspotsView(
            hotspots=table.hotspots[: params.max_rows],
            pareto_statement=pareto_statement(table),
            calibration=ctx.inputs.maybe("evolution.calibration", Calibration),
            color_metrics=("hotspot_score", "revisions_12m", "relative_churn", "defect_density"),
        )
        return StepResult(artifacts={"view.hotspots": view})
