"""View models of the UI (Abschnitt 14.3). Every analysis module produces the view models of its page
itself (stage 7, ``explain.view.<name>``); the API passes them through ``GET /analyses/{aid}/views/{key}``.

Design rules for all views: values carry their context (percentile, threshold, source), ``None`` means
"not determinable" (rendered as "–" with reason), every item links via entity IDs or fingerprints.
"""

from typing import Literal

from pydantic import AwareDatetime, Field

from app.domain.models.analysis import (
    Calibration,
    Hotspot,
    LintRuleCount,
    ModuleKnowledge,
    RiskProfile,
    StyleDeviation,
    Vulnerability,
)
from app.domain.models.common import CodeSpan, Dimension, Effort, Grade, Model, NonEmptyStr, Severity
from app.domain.models.contracts import ContractEndpoint
from app.domain.models.dependencies import Package
from app.domain.models.findings import Finding, Judgement
from app.domain.models.llm import LlmPreview, LlmUsageSummary
from app.domain.models.measures import MatrixPoint, Measure, PlanStep
from app.domain.models.metrics import MetricDef
from app.domain.models.report import (
    CalibrationSummary,
    CoverageSummary,
    DataSnapshotRef,
    ManagementSummary,
    Ref,
    Robustness,
)
from app.domain.models.scores import DimensionScore, GradeImpact, OverallScore, SubRating
from app.domain.models.system import SystemConnection, SystemRepo
from app.domain.models.timeline import ApiStability, MetricDrift, ModuleDrift, TimelineSeries

# --- shared building blocks -------------------------------------------------------------------------------


class FindingCardData(Model):
    """Everything a compact ``FindingCard`` needs (FE-02, FE-12, PowerPoint, report, VS Code)."""

    fingerprint: NonEmptyStr
    rank: int | None = Field(default=None, ge=1)
    rule_id: NonEmptyStr
    title: NonEmptyStr
    summary: str
    dimension: Dimension
    severity: Severity
    is_candidate: bool = False
    impact: GradeImpact | None = None
    """Most relevant expected impact (simulation)."""
    effort: Effort | None = None
    verdict: Literal["confirmed", "downgraded", "unclear"] | None = None
    primary_entity: str | None = None
    primary_span: CodeSpan | None = None
    bundled: tuple[str, ...] = ()
    """Other fingerprints at the same node (Fix-First bundle)."""


class LabeledValue(Model):
    label: NonEmptyStr
    value: float | None
    unit: str | None = None
    metric_id: str | None = None
    percentile: float | None = Field(default=None, ge=0.0, le=1.0)
    reason_if_null: str | None = None


class EntityRow(Model):
    entity_id: NonEmptyStr
    label: NonEmptyStr
    values: dict[str, float | None] = Field(default_factory=dict)
    """Metric ID → value."""
    finding_fingerprints: tuple[str, ...] = ()


# --- BE-24: overview, findings index, dimensions, methodology ---------------------------------------------


class Hero(Model):
    overall: OverallScore
    grade_label: NonEmptyStr
    """Plain-language grade label, e.g. "Befriedigend"."""
    management_summary: ManagementSummary
    commit_sha: NonEmptyStr
    commit_date: AwareDatetime
    coverage: CoverageSummary


class PlanTeaser(Model):
    statement: str
    from_grade: Grade | None
    to_grade: Grade | None
    measure_count: int = Field(ge=0)
    matrix: tuple[MatrixPoint, ...] = ()


class SinceLast(Model):
    previous_analysis_id: NonEmptyStr
    new: int = Field(ge=0)
    resolved: int = Field(ge=0)


class DriftTeaser(Model):
    bad: int = Field(ge=0)
    good: int = Field(ge=0)
    since_label: NonEmptyStr
    """E.g. ``03/2025``."""


class OverviewView(Model):
    """``view.overview`` (FE-02): answers in 5 seconds: how are we doing, is it getting better, what is the
    biggest risk, what do we do."""

    hero: Hero
    dimensions: tuple[DimensionScore, ...]
    top_findings: tuple[FindingCardData, ...]
    plan_teaser: PlanTeaser
    mini_map_view_key: str | None = None
    """Key of a ``view.graph.module.*`` view for the mini architecture map."""
    since_last: SinceLast | None = None
    drift_teaser: DriftTeaser | None = None


class FacetCount(Model):
    value: NonEmptyStr
    count: int = Field(ge=0)


class FindingsIndexView(Model):
    """``view.findings_index``: facets for the filterable findings list (items come from ``/findings``)."""

    total: int = Field(ge=0)
    dimensions: tuple[FacetCount, ...]
    severities: tuple[FacetCount, ...]
    rules: tuple[FacetCount, ...]
    modules: tuple[FacetCount, ...]
    candidates: int = Field(ge=0)


class SubMetricView(Model):
    rating: SubRating
    definition: MetricDef | None = None
    percentile: float | None = Field(default=None, ge=0.0, le=1.0)
    contributors: tuple[EntityRow, ...] = ()


class DimensionView(Model):
    """``view.dimension.<d>``."""

    score: DimensionScore
    sub_metrics: tuple[SubMetricView, ...]
    findings: tuple[FindingCardData, ...] = ()
    not_iso_note: str | None = None
    """Set for ``knowledge`` ("zusätzlich, nicht ISO 25010")."""


class RuleSummary(Model):
    id: NonEmptyStr
    title: NonEmptyStr
    dimension: str
    module: NonEmptyStr
    literature: tuple[str, ...] = ()
    one_liner: str | None = None


class ThresholdView(Model):
    metric_id: NonEmptyStr
    description: str
    value: float | str
    source: NonEmptyStr


class LiteratureView(Model):
    id: NonEmptyStr
    citation: NonEmptyStr


class MethodologyView(Model):
    """``view.methodology`` (FE-11)."""

    metrics: tuple[MetricDef, ...]
    rules: tuple[RuleSummary, ...]
    thresholds: tuple[ThresholdView, ...] = ()
    tool_versions: dict[str, str]
    data_snapshots: tuple[DataSnapshotRef, ...] = ()
    determinism: str
    security_promise: str
    robustness: Robustness | None = None
    calibration: CalibrationSummary | None = None
    coverage: CoverageSummary
    literature: tuple[LiteratureView, ...]
    llm_usage: LlmUsageSummary


# --- BE-10 / BE-11: architecture --------------------------------------------------------------------------


class StyleBanner(Model):
    style: NonEmptyStr
    confidence: float = Field(ge=0.0, le=1.0)
    alternatives: tuple[tuple[str, float], ...] = ()
    why: str
    rule_source: NonEmptyStr


class ArchitectureStyleView(Model):
    """``view.architecture.style`` (BE-10)."""

    banner: StyleBanner
    explicit_configs: tuple[str, ...] = ()


class LayerBand(Model):
    layer: NonEmptyStr
    modules: tuple[str, ...]
    file_count: int = Field(ge=0)
    violations_out: int = Field(ge=0)


class ArchitectureLayersView(Model):
    """``view.architecture.layers`` (BE-10)."""

    layers: tuple[LayerBand, ...]
    violation_finding_fingerprints: tuple[str, ...] = ()


class AreaCell(Model):
    source: NonEmptyStr
    target: NonEmptyStr
    weight: float = Field(ge=0.0)
    is_violation: bool = False
    in_cycle: bool = False


class CycleOverview(Model):
    members: tuple[str, ...]
    is_runtime: bool
    finding_fingerprint: str | None = None


class ArchitectureInsightsView(Model):
    """``view.architecture.insights`` (BE-11): architecture as answers instead of a ball of wool."""

    area_matrix: tuple[AreaCell, ...]
    heaviest_modules: tuple[EntityRow, ...]
    cycles: tuple[CycleOverview, ...]
    attention: tuple[FindingCardData, ...] = ()


# --- BE-13/14/16/17: hotspots and quality -----------------------------------------------------------------


class HotspotsView(Model):
    """``view.hotspots`` (BE-14)."""

    hotspots: tuple[Hotspot, ...]
    pareto_statement: str | None = None
    calibration: Calibration | None = None
    color_metrics: tuple[str, ...] = ()


class QualityComplexityView(Model):
    """``view.quality.complexity`` (BE-13)."""

    profiles: tuple[RiskProfile, ...]
    worst_functions: tuple[EntityRow, ...] = ()
    duplicated_line_share: float | None = None
    near_duplicate_rate: float | None = None
    clone_fingerprints: tuple[str, ...] = ()


class QualityLintView(Model):
    """``view.quality.lint`` (BE-16)."""

    mode: Literal["baseline", "repo_config"]
    density_per_kloc: dict[Severity, float] = Field(default_factory=dict)
    top_rules: tuple[LintRuleCount, ...] = ()
    tools_not_applicable: dict[str, str] = Field(default_factory=dict)
    declared_standards: tuple[str, ...] = ()
    convention_entropy: float | None = None
    curated_rule_fingerprints: tuple[str, ...] = ()


class QualityTestsView(Model):
    """``view.quality.tests`` (BE-17). Static test referencing is never called "Coverage" (2.5)."""

    test_ratio: float | None = None
    coevolution: float | None = None
    static_reference_share: float | None = None
    static_reference_2hop_share: float | None = None
    modules: tuple[EntityRow, ...] = ()
    imported_coverage_source: str | None = None
    imported_coverage_line_rate: float | None = None
    no_coverage_note: str


class CareView(Model):
    """``view.care`` (BE-16): "Team & Pflege", part maintenance."""

    style_consistency: float | None = None
    deviations: tuple[StyleDeviation, ...] = ()
    lint_density_per_kloc: float | None = None
    rework_rate: float | None = None
    dead_code_fingerprints: tuple[str, ...] = ()
    cross_module_commit_share: float | None = None
    outdated_dependency_share: float | None = None


# --- BE-18 / BE-15 / BE-08 --------------------------------------------------------------------------------


class SecurityView(Model):
    """``view.security`` (BE-18)."""

    vulnerabilities: tuple[Vulnerability, ...]
    secrets: tuple[FindingCardData, ...] = ()
    """Always redacted (never plaintext)."""
    sast: tuple[FindingCardData, ...] = ()
    config: tuple[FindingCardData, ...] = ()
    data_snapshots: tuple[DataSnapshotRef, ...] = ()
    coverage_notes: tuple[str, ...] = ()


class TeamView(Model):
    """``view.team`` (BE-15). Authors only pseudonymous or display names, never e-mail."""

    truck_factor: int | None = None
    modules: tuple[ModuleKnowledge, ...] = ()
    orphaned_hotspots: tuple[FindingCardData, ...] = ()
    knowledge_islands: tuple[EntityRow, ...] = ()
    many_cooks: tuple[FindingCardData, ...] = ()
    conway_gaps: tuple[FindingCardData, ...] = ()
    congruence: float | None = None
    proxy_note: str


class DependenciesView(Model):
    """``view.dependencies`` (BE-08)."""

    packages: tuple[Package, ...]
    outdated_share: float | None = None
    mean_major_lag: float | None = None
    data_snapshots: tuple[DataSnapshotRef, ...] = ()


# --- BE-19 / BE-22 / BE-25 / BE-27 / BE-23 ----------------------------------------------------------------


class DataflowEntry(Model):
    entity_id: NonEmptyStr
    entity_name: NonEmptyStr
    reach: int = Field(ge=0)
    layers: dict[str, tuple[str, ...]]
    endpoints: tuple[ContractEndpoint, ...] = ()
    leaks: tuple[str, ...] = ()


class DataflowView(Model):
    """``view.dataflow`` (BE-19)."""

    flows: tuple[DataflowEntry, ...]


class PlanView(Model):
    """``view.plan`` (BE-22)."""

    measures: tuple[Measure, ...]
    steps: tuple[PlanStep, ...]
    grade_path: tuple[str, ...]
    statement: str
    matrix: tuple[MatrixPoint, ...]
    simulator_available: bool
    assumptions_note: str


class TimelineView(Model):
    """``view.timeline`` (BE-25)."""

    series: tuple[TimelineSeries, ...]
    drift: tuple[MetricDrift, ...]
    module_drift: tuple[ModuleDrift, ...] = ()
    api_stability: ApiStability | None = None
    score_series: TimelineSeries | None = None
    cutoff_label: str | None = None


class SystemView(Model):
    """``view.system`` (BE-27). Also used for monorepo sub-systems."""

    repos: tuple[SystemRepo, ...]
    connections: tuple[SystemConnection, ...]
    findings: tuple[FindingCardData, ...] = ()
    is_monorepo: bool = False


class LlmUsageView(Model):
    """``view.llm_usage`` (BE-23): AI cost counter."""

    usage: LlmUsageSummary
    previews: tuple[LlmPreview, ...] = ()
    judgements: dict[str, Judgement] = Field(default_factory=dict)


# --- generic finding detail (API ``GET /findings/{fp}``) --------------------------------------------------


class SnippetView(Model):
    span: CodeSpan
    language: str | None = None
    content: str
    highlight: tuple[int, int]
    """Highlighted line range (inclusive) inside the snippet."""
    first_line: int = Field(ge=1)


class FindingDetail(Model):
    """Response of ``GET /analyses/{aid}/findings/{fingerprint}``: the full finding plus snippets, rule
    explanation and judgement (or the LLM preview when the LLM is switched off)."""

    finding: Finding
    rank: int | None = Field(default=None, ge=1)
    snippets: tuple[SnippetView, ...] = ()
    rule: RuleSummary | None = None
    explain: str | None = None
    preview: LlmPreview | None = None
    related: tuple[Ref, ...] = ()
