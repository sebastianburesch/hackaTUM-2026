"""``analyze.drift`` (BE-25, phase C) – drift with a baseline [POC: ``timeline.build_timeline``].

- Baseline band per repo series from the points in the year before the cutoff (default 2025-03-01):
  median ± max(2 · 1.4826 · MAD, 5 % of the median) (``app.domain.algorithms.stats.baseline_band``).
- Latest point after the cutoff outside the band → drift; the metric direction decides ``good``/``bad``, neutral
  metrics (size) → ``neutral``. The two latest points after the cutoff outside on the same side = sustained,
  otherwise ``emerging_good``/``emerging_bad``. Drift is not automatically bad.
- Count-like metrics drift on their ``:per_kloc`` series only (the raw series grow with the repository).
- Module drift: last snapshot before the cutoff vs HEAD per module and metric; a module missing in either
  snapshot gives ``null`` ("nicht vergleichbar"), never 0 [CA].
- Plausibility: a jump of the import resolution rate between two consecutive snapshots flags the later one;
  drift statements resting on a flagged snapshot get ``confidence = reduced``.
- API stability: added/removed ``METHOD route`` between the cutoff snapshot and HEAD.
- Drift score per snapshot: share (0–100) of the directional metrics with a baseline band whose value lies on the
  worse side of the band at that snapshot.
"""

from datetime import timedelta
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.stats import baseline_band
from app.domain.models.common import Direction
from app.domain.models.contracts import ContractIndex
from app.domain.models.parse import ImportCoverage
from app.domain.models.rules import RuleCatalog
from app.domain.models.timeline import (
    ApiStability,
    BaselineBand,
    DriftReport,
    DriftStatus,
    MetricDrift,
    ModuleDrift,
    SeriesPoint,
    SnapshotList,
    SnapshotRef,
    TimelineSeries,
    TimelineSeriesSet,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.timeline._common import PER_KLOC, cutoff_datetime, direction_of, r6

REPO = "repo:"


class DriftParams(StepParams):
    baseline_days: int = Field(default=365, ge=1)
    """Baseline = the year before the cutoff."""
    band_k: float = Field(default=2.0, gt=0.0)
    band_min_relative: float = Field(default=0.05, ge=0.0)
    min_baseline_points: int = Field(default=2, ge=1)
    """heuristic:be-25 – a band from a single point is no baseline."""
    import_coverage_jump: float = Field(default=0.15, gt=0.0, le=1.0)
    """heuristic:be-25 – absolute change of the import resolution rate that flags a snapshot."""


def drift_of(
    series: TimelineSeries,
    cutoff_start: float,
    cutoff: float,
    direction: Direction,
    flagged: set[str],
    params: DriftParams,
) -> MetricDrift:
    """Drift of one series; ``cutoff_start``/``cutoff`` are POSIX timestamps of the baseline window."""
    points = [p for p in series.points if p.value is not None]
    baseline = [
        p.value for p in points if cutoff_start <= p.date.timestamp() < cutoff and p.value is not None
    ]
    after = [p for p in points if p.date.timestamp() >= cutoff]
    band = (
        baseline_band(baseline, params.band_k, params.band_min_relative)
        if len(baseline) >= params.min_baseline_points
        else None
    )
    band_model = (
        BaselineBand(
            metric_id=series.metric_id,
            median=r6(band.median),
            lower=r6(band.lower),
            upper=r6(band.upper),
            points=band.points,
        )
        if band is not None
        else None
    )
    if band_model is None or not after:
        return MetricDrift(
            metric_id=series.metric_id, band=band_model, status="insufficient_data", delta_vs_baseline=None
        )

    def side(value: float) -> int:
        return 1 if value > band_model.upper else -1 if value < band_model.lower else 0

    last = after[-1]
    assert last.value is not None
    current = side(last.value)
    sustained = current != 0 and len(after) >= 2 and side(after[-2].value or 0.0) == current
    status: DriftStatus
    if current == 0:
        status = "within"
    elif direction is Direction.NEUTRAL:
        status = "neutral"
    else:
        good = (current > 0) == (direction is Direction.HIGHER_IS_BETTER)
        status = ("good" if good else "bad") if sustained else ("emerging_good" if good else "emerging_bad")
    used = {last.snapshot_sha} | ({after[-2].snapshot_sha} if sustained else set())
    return MetricDrift(
        metric_id=series.metric_id,
        band=band_model,
        status=status,
        delta_vs_baseline=r6(last.value - band_model.median),
        sustained=sustained,
        confidence="reduced" if used & flagged else "normal",
    )


def drift_series(series_set: TimelineSeriesSet) -> list[TimelineSeries]:
    """Repo series that carry a drift statement: the normalized one wins over its raw count series."""
    repo = [s for s in series_set.series if s.entity_id == REPO]
    normalized = {s.metric_id.removesuffix(f":{PER_KLOC}") for s in repo if s.normalization == PER_KLOC}
    return [s for s in repo if s.normalization == PER_KLOC or s.metric_id not in normalized]


def all_drifts(
    series_set: TimelineSeriesSet,
    cutoff_date: str | None,
    flagged: set[str],
    rules: RuleCatalog,
    params: DriftParams,
) -> tuple[MetricDrift, ...]:
    cutoff = cutoff_datetime(cutoff_date)
    start = (cutoff - timedelta(days=params.baseline_days)).timestamp()
    return tuple(
        drift_of(s, start, cutoff.timestamp(), direction_of(s.metric_id, rules), flagged, params)
        for s in sorted(drift_series(series_set), key=lambda s: s.metric_id)
    )


def drift_score_series(
    series_set: TimelineSeriesSet,
    drifts: tuple[MetricDrift, ...],
    rules: RuleCatalog,
    usable: list[SnapshotRef],
) -> tuple[SeriesPoint, ...]:
    """Per snapshot: 100 × (metrics worse than their baseline band) / (metrics with a band and a value)."""
    bands = {d.metric_id: d.band for d in drifts if d.band is not None}
    tracked = [
        (s, bands[s.metric_id], direction_of(s.metric_id, rules))
        for s in drift_series(series_set)
        if s.metric_id in bands and direction_of(s.metric_id, rules) is not Direction.NEUTRAL
    ]
    values = [{p.snapshot_sha: p.value for p in s.points} for s, _band, _direction in tracked]
    points = []
    for snap in usable:
        considered = worse = 0
        for (_series, band, direction), by_sha in zip(tracked, values, strict=True):
            value = by_sha.get(snap.sha)
            if value is None:
                continue
            considered += 1
            higher_is_better = direction is Direction.HIGHER_IS_BETTER
            if (value < band.lower) if higher_is_better else (value > band.upper):
                worse += 1
        points.append(
            SeriesPoint(
                snapshot_sha=snap.sha,
                date=snap.date,
                value=r6(100.0 * worse / considered) if considered else None,
            )
        )
    return tuple(points)


def before_snapshot(snapshots: SnapshotList, processed: set[str]) -> SnapshotRef | None:
    """The cutoff snapshot (marker ``cutoff``), else the last processed snapshot before the cutoff date."""
    cutoff = cutoff_datetime(snapshots.cutoff_date)
    marked = [
        s for s in snapshots.snapshots if "cutoff" in s.markers and s.sha in processed and not s.is_head
    ]
    if marked:
        return marked[-1]
    earlier = [s for s in snapshots.snapshots if s.date < cutoff and s.sha in processed and not s.is_head]
    return earlier[-1] if earlier else None


def module_drift(series_set: TimelineSeriesSet, before: str | None, head: str) -> tuple[ModuleDrift, ...]:
    rows = []
    for s in series_set.module_series:
        values = {p.snapshot_sha: p.value for p in s.points}
        old = values.get(before) if before is not None else None
        new = values.get(head)
        rows.append(
            ModuleDrift(
                module_id=s.entity_id,
                metric_id=s.metric_id,
                before=old,
                after=new,
                delta=r6(new - old) if old is not None and new is not None else None,
            )
        )
    return tuple(sorted(rows, key=lambda r: (r.module_id, r.metric_id)))


@register_step
class DriftStep(PipelineStep):
    id: ClassVar[str] = "analyze.drift"
    module_id: ClassVar[str] = "be-25"
    stage = Stage.ANALYZE
    scope = Scope.HISTORY
    version: ClassVar[str] = "2"
    requires: ClassVar[tuple[str, ...]] = ("timeline.series", "repo.snapshots")
    snapshot_requires: ClassVar[tuple[str, ...]] = ("coverage.imports", "contracts.index")
    analysis_kinds: ClassVar[frozenset[str]] = frozenset({"repo"})
    provides: ClassVar[tuple[str, ...]] = ("timeline.drift",)
    Params: ClassVar[type[StepParams]] = DriftParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, DriftParams)
        series_set = ctx.inputs.get("timeline.series", TimelineSeriesSet)
        snapshots = ctx.inputs.get("repo.snapshots", SnapshotList)
        processed = set(ctx.inputs.snapshots())
        usable = [s for s in snapshots.snapshots if s.sha in processed]

        flagged: list[str] = []
        previous: float | None = None
        for snap in usable:
            coverage = ctx.inputs.at(snap.sha).maybe("coverage.imports", ImportCoverage)
            rate = coverage.resolution_rate if coverage is not None else None
            if (
                rate is not None
                and previous is not None
                and abs(rate - previous) > params.import_coverage_jump
            ):
                flagged.append(snap.sha)
            if rate is not None:
                previous = rate

        before = before_snapshot(snapshots, processed)
        head = snapshots.head.sha
        api = None
        if before is not None and head in processed:
            old_index = ctx.inputs.at(before.sha).maybe("contracts.index", ContractIndex)
            new_index = ctx.inputs.at(head).maybe("contracts.index", ContractIndex)
            if old_index is not None and new_index is not None:
                old = {f"{e.method} {e.route}" for e in old_index.endpoints}
                new = {f"{e.method} {e.route}" for e in new_index.endpoints}
                api = ApiStability(added=tuple(sorted(new - old)), removed=tuple(sorted(old - new)))

        drifts = all_drifts(series_set, snapshots.cutoff_date, set(flagged), ctx.rules, params)
        report = DriftReport(
            cutoff_sha=before.sha if before is not None else None,
            metrics=drifts,
            modules=module_drift(series_set, before.sha if before is not None else None, head),
            api_stability=api,
            flagged_snapshots=tuple(flagged),
            score_series=drift_score_series(series_set, drifts, ctx.rules, usable),
        )
        return StepResult(artifacts={"timeline.drift": report})
