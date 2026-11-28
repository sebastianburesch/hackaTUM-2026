"""Comparison of two commits (Abschnitt 11.5, BE-26). Drift is not automatically bad.

Both sides are snapshots of the same analysis (the timeline snapshots and HEAD): every snapshot was analysed with
the same pipeline, so the comparison is a pure projection of stored artefacts and needs no new analysis."""

from typing import Literal

from pydantic import AwareDatetime, Field

from app.domain.models.common import Dimension, Direction, Model, NonEmptyStr

VerdictKind = Literal["improved", "worsened", "mixed", "unchanged"]
DriftClass = Literal["refactoring", "erosion", "restructuring", "stable"]
FindingStatus = Literal["new", "resolved", "persisting", "changed"]


class CompareSnapshot(Model):
    """A commit that can be compared: a timeline snapshot or HEAD of the analysis."""

    sha: NonEmptyStr
    date: AwareDatetime
    label: str | None = None
    """Tag name or pinned date (e.g. the cutoff ``2025-03-01``)."""
    markers: tuple[str, ...] = ()
    is_head: bool = False
    score: float | None = Field(default=None, ge=0.0, le=100.0)


class ComparePresetOption(Model):
    id: NonEmptyStr
    """``ai-era`` (cutoff → HEAD), ``previous`` (last snapshot → HEAD), ``first`` (oldest → HEAD), ``tag`` (last tag
    → HEAD)."""
    label: NonEmptyStr
    base_sha: NonEmptyStr
    head_sha: NonEmptyStr


class CompareOptions(Model):
    """``GET /analyses/{aid}/compare/options``."""

    analysis_id: NonEmptyStr
    snapshots: tuple[CompareSnapshot, ...]
    """Oldest first, HEAD last."""
    presets: tuple[ComparePresetOption, ...] = ()


class FindingDelta(Model):
    fingerprint: NonEmptyStr
    base_fingerprint: str | None = None
    """Differs from ``fingerprint`` when matched via member overlap [CA]."""
    rule_id: NonEmptyStr
    status: FindingStatus
    title: str
    severity: str | None = None
    dimension: Dimension | None = None
    facts: tuple[str, ...] = ()
    """E.g. "added modules: x, y"."""


class MetricDelta(Model):
    metric_id: NonEmptyStr
    entity_id: str = "repo:"
    name: str | None = None
    """Catalog name of the metric (``None`` for areas and the overall score)."""
    group: str | None = None
    """Topic of the metric (size, structure, complexity, …) for the side-by-side table."""
    unit: str | None = None
    direction: Direction | None = None
    base: float | None
    head: float | None
    delta: float | None
    relative: float | None = None
    normalization: str | None = None
    within_noise: bool = True
    improved: bool | None = None
    """``True``/``False`` outside the noise band for directional metrics; ``None`` = neutral or not comparable."""
    significant: bool | None = None
    p_value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None


class WaterfallItem(Model):
    dimension: Dimension
    weight: float = Field(ge=0.0)
    delta_score: float
    contribution: float
    """Score points ``w_d · Δscore_d``; the items sum exactly to Δoverall score."""


class Waterfall(Model):
    base_score: float
    head_score: float
    items: tuple[WaterfallItem, ...]


class ModuleEdgeGrowth(Model):
    source: NonEmptyStr
    target: NonEmptyStr
    base_sites: int | None
    head_sites: int
    growth_qualifies: bool | None
    """``None`` = a module did not exist in base (not comparable)."""
    sites_per_kloc: float | None = None
    outgoing_share: float | None = None
    files_share: float | None = None
    reverse_exists: bool = False
    same_cycle: bool = False
    projection: Literal["broad", "product"] = "broad"


class ArchitectureDiff(Model):
    added_edges: tuple[str, ...] = ()
    removed_edges: tuple[str, ...] = ()
    changed_edges: tuple[str, ...] = ()
    new_cycles: tuple[str, ...] = ()
    resolved_cycles: tuple[str, ...] = ()
    new_violations: tuple[str, ...] = ()
    resolved_violations: tuple[str, ...] = ()
    propagation_cost_delta: float | None = None
    edge_set_jaccard_distance: float | None = Field(default=None, ge=0.0, le=1.0)
    growing_edges: tuple[ModuleEdgeGrowth, ...] = ()
    drift_class: DriftClass
    base_style: str | None = None
    head_style: str | None = None
    base_style_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    head_style_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    added_modules: tuple[str, ...] = ()
    removed_modules: tuple[str, ...] = ()


class EraSignal(Model):
    id: NonEmptyStr
    """E.g. ``rework``, ``commit_size``, ``missing_tests``, ``style_deviation``, ``ai_markers``, ``survival``,
    ``erosion_speed``."""
    label: NonEmptyStr
    before: float | None
    after: float | None
    direction: Literal["better", "worse", "neutral"] | None
    evidence: str
    is_indication: bool = True
    """UI wording "indication" (Abschnitt 2.5)."""


class EraIndicators(Model):
    window_before: tuple[AwareDatetime, AwareDatetime]
    window_after: tuple[AwareDatetime, AwareDatetime]
    signals: tuple[EraSignal, ...]


class Verdict(Model):
    kind: VerdictKind
    significant: bool
    reasoning: str
    """Text block with the top-3 waterfall contributions and the drift class."""


class ComparisonSide(Model):
    analysis_id: NonEmptyStr
    commit_sha: str | None
    commit_date: AwareDatetime | None
    label: str | None = None
    score: float | None


class FindingCounts(Model):
    new: int = Field(default=0, ge=0)
    resolved: int = Field(default=0, ge=0)
    changed: int = Field(default=0, ge=0)
    persisting: int = Field(default=0, ge=0)


class Comparison(Model):
    base: ComparisonSide
    head: ComparisonSide
    verdict: Verdict
    waterfall: Waterfall
    dimension_deltas: tuple[MetricDelta, ...]
    metric_deltas: tuple[MetricDelta, ...] = ()
    findings: tuple[FindingDelta, ...] = ()
    finding_counts: FindingCounts = Field(default_factory=FindingCounts)
    architecture: ArchitectureDiff
    era: EraIndicators | None = None
    module_table: tuple[MetricDelta, ...] = ()
    compare_url: str | None = None
