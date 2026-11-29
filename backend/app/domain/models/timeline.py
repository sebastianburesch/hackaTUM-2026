"""Snapshots, timeline series and drift (Abschnitt 11.5, BE-01, BE-25)."""

from datetime import datetime
from typing import Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from app.domain.models.common import Model, NonEmptyStr, Sha

SnapshotMarker = Literal["head", "baseline", "cutoff", "tag", "grid"]


class SnapshotRef(Model):
    sha: Sha
    date: AwareDatetime
    """Committer date of the snapshot commit (UTC)."""
    is_head: bool = False
    markers: tuple[SnapshotMarker, ...] = ()
    label: str | None = None
    """E.g. the tag name or ``2025-03-01``."""


class SnapshotList(Model):
    """Artifact ``repo.snapshots``: sorted by date ascending, HEAD last."""

    snapshots: tuple[SnapshotRef, ...]
    strategy: NonEmptyStr
    cutoff_date: str | None = None
    """Pinned date (``2025-03-01``); the last first-parent commit before it carries marker ``cutoff``."""

    @model_validator(mode="after")
    def _valid(self) -> Self:
        if not self.snapshots:
            raise ValueError("at least the HEAD snapshot is required")
        dates = [s.date for s in self.snapshots]
        if dates != sorted(dates):
            raise ValueError("snapshots must be sorted by date")
        heads = [s for s in self.snapshots if s.is_head]
        if len(heads) != 1 or not self.snapshots[-1].is_head:
            raise ValueError("exactly one HEAD snapshot, and it must be the last one")
        shas = [s.sha for s in self.snapshots]
        if len(set(shas)) != len(shas):
            raise ValueError("duplicate snapshot SHAs")
        return self

    @property
    def head(self) -> SnapshotRef:
        return self.snapshots[-1]

    @property
    def timeline(self) -> tuple[SnapshotRef, ...]:
        """All snapshots except HEAD (processed in phase B)."""
        return self.snapshots[:-1]


class EventMarker(Model):
    date: AwareDatetime
    kind: Literal["tag", "cutoff", "release", "other"]
    label: NonEmptyStr


class SeriesPoint(Model):
    snapshot_sha: Sha
    date: datetime
    value: float | None
    """``None`` = not determinable at this snapshot (shown as gap, never as 0)."""


class TimelineSeries(Model):
    metric_id: NonEmptyStr
    entity_id: str = "repo:"
    normalization: str | None = None
    """E.g. ``per_kloc``; series are normalized to the code size where meaningful [POC]."""
    points: tuple[SeriesPoint, ...]


class StyleFit(Model):
    style: NonEmptyStr
    fit: float = Field(ge=0.0, le=1.0)


class StyleSnapshot(Model):
    """Recognized architecture template at one snapshot (``model.architecture`` of that snapshot)."""

    snapshot_sha: Sha
    date: datetime
    style: NonEmptyStr
    confidence: float = Field(ge=0.0, le=1.0)
    alternatives: tuple[StyleFit, ...] = ()
    """Other templates with their fit, best first."""


class TimelineSeriesSet(Model):
    series: tuple[TimelineSeries, ...]
    events: tuple[EventMarker, ...] = ()
    module_series: tuple[TimelineSeries, ...] = ()
    """Per-module values per snapshot (LOC, complexity, test ratio, …)."""
    styles: tuple[StyleSnapshot, ...] = ()
    """Architecture template per snapshot (oldest first)."""


class BaselineBand(Model):
    """Median ± max(2 · 1.4826 · MAD, 5 % of the median) over the baseline year [POC]."""

    metric_id: NonEmptyStr
    median: float
    lower: float
    upper: float
    points: int = Field(ge=0)


DriftStatus = Literal[
    "good", "bad", "neutral", "within", "emerging_good", "emerging_bad", "insufficient_data"
]


class MetricDrift(Model):
    metric_id: NonEmptyStr
    band: BaselineBand | None
    status: DriftStatus
    delta_vs_baseline: float | None
    sustained: bool = False
    confidence: Literal["normal", "reduced"] = "normal"
    """``reduced`` when the import coverage jumped at the snapshot (plausibility check)."""


class ModuleDrift(Model):
    module_id: NonEmptyStr
    metric_id: NonEmptyStr
    before: float | None
    after: float | None
    delta: float | None
    """``None`` = module missing in one of both snapshots ("nicht vergleichbar") [CA]."""


class ApiStability(Model):
    added: tuple[str, ...]
    removed: tuple[str, ...]
    """Sets of ``METHOD route`` between the cutoff snapshot and HEAD."""


class DriftReport(Model):
    cutoff_sha: str | None
    metrics: tuple[MetricDrift, ...]
    modules: tuple[ModuleDrift, ...] = ()
    api_stability: ApiStability | None = None
    flagged_snapshots: tuple[str, ...] = ()
    """Snapshots with implausible coverage jumps (13.3)."""
    score_series: tuple[SeriesPoint, ...] = ()
    """Drift score per snapshot: share (0–100) of the directional metrics with a baseline band whose value is on
    the worse side of the band; ``None`` where no such metric has a value."""
