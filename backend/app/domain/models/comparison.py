"""Comparison of two analyses (Abschnitt 11.5, BE-26). Drift is not automatically bad."""

from typing import Literal

from pydantic import AwareDatetime, Field

from app.domain.models.common import Dimension, Grade, Model, NonEmptyStr

VerdictKind = Literal["improved", "worsened", "mixed", "unchanged"]
DriftClass = Literal["refactoring", "erosion", "restructuring", "stable"]
FindingStatus = Literal["new", "resolved", "persisting", "changed"]


class ComparePreset(Model):
    id: NonEmptyStr
    """E.g. ``ai-march-2025``, ``last-6-months``, ``last-release``, ``tags``."""
    label: NonEmptyStr
    base_sha: str | None
    head_sha: str | None
    base_label: str | None = None
    head_label: str | None = None
    available: bool = True
    reason: str | None = None


class FindingDelta(Model):
    fingerprint: NonEmptyStr
    base_fingerprint: str | None = None
    """Differs from ``fingerprint`` when matched via member overlap [CA]."""
    rule_id: NonEmptyStr
    status: FindingStatus
    title: str
    facts: tuple[str, ...] = ()
    """E.g. "hinzugekommene Module: x, y"."""


class MetricDelta(Model):
    metric_id: NonEmptyStr
    entity_id: str = "repo:"
    base: float | None
    head: float | None
    delta: float | None
    relative: float | None = None
    normalization: str | None = None
    within_noise: bool = True
    significant: bool | None = None
    p_value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None


class WaterfallItem(Model):
    dimension: Dimension
    weight: float = Field(ge=0.0)
    delta_rating: float
    contribution: float
    """``w_d · Δrating_d``; the items sum exactly to Δoverall."""


class Waterfall(Model):
    base_rating: float
    head_rating: float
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


class EraSignal(Model):
    id: NonEmptyStr
    """E.g. ``rework``, ``commit_size``, ``near_duplicates``, ``missing_tests``, ``style_deviation``,
    ``ai_markers``, ``survival``, ``erosion_speed``."""
    label: NonEmptyStr
    before: float | None
    after: float | None
    direction: Literal["better", "worse", "neutral"] | None
    evidence: str
    is_indication: bool = True
    """UI wording "Indiz" (Abschnitt 2.5)."""


class EraIndicators(Model):
    window_before: tuple[AwareDatetime, AwareDatetime]
    window_after: tuple[AwareDatetime, AwareDatetime]
    signals: tuple[EraSignal, ...]


class Verdict(Model):
    kind: VerdictKind
    significant: bool
    reasoning: str
    """Text block with the top-3 waterfall contributions and the drift class (optionally LLM-paraphrased)."""
    reasoning_provenance: Literal["template", "llm"] = "template"


class ComparisonSide(Model):
    analysis_id: NonEmptyStr
    commit_sha: str | None
    commit_date: AwareDatetime | None
    grade: Grade | None
    score: float | None


class Comparison(Model):
    base: ComparisonSide
    head: ComparisonSide
    preset: str | None = None
    verdict: Verdict
    waterfall: Waterfall
    dimension_deltas: tuple[MetricDelta, ...]
    metric_deltas: tuple[MetricDelta, ...] = ()
    findings: tuple[FindingDelta, ...] = ()
    architecture: ArchitectureDiff
    era: EraIndicators | None = None
    module_table: tuple[MetricDelta, ...] = ()
    compare_url: str | None = None
