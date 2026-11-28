"""Stage-5 analysis artifacts with a fixed contract (Abschnitt 14.2). Each model is owned by exactly one
producer module (see ``app/contracts/artifacts.py``); fields marked ``None`` mean "not determinable"."""

from typing import Literal

from pydantic import AwareDatetime, Field

from app.domain.models.common import CodeSpan, LineSpan, Model, NonEmptyStr, Severity

# --- structure.summary (BE-11) ----------------------------------------------------------------------------


class CycleSummary(Model):
    members: tuple[str, ...]
    """Sorted entity IDs (modules or files)."""
    level: Literal["module", "file"]
    is_runtime: bool
    """[CA] Exists in the product projection (runtime imports between production files)."""
    edge_count: int = Field(ge=0)
    code_share: float | None = Field(default=None, ge=0.0, le=1.0)


class StructureSummary(Model):
    """Artifact ``structure.summary``: input for grading, simulation, timeline and comparison."""

    propagation_cost_file: float | None = Field(default=None, ge=0.0, le=1.0)
    propagation_cost_module: float | None = Field(default=None, ge=0.0, le=1.0)
    propagation_cost_file_product: float | None = Field(default=None, ge=0.0, le=1.0)
    module_cycle_count: int = Field(ge=0)
    module_cycle_count_product: int = Field(ge=0)
    largest_module_cycle: int = Field(ge=0)
    file_cycle_count: int = Field(ge=0)
    largest_file_cycle: int = Field(ge=0)
    code_share_in_module_cycles: float | None = Field(default=None, ge=0.0, le=1.0)
    modularity_q: float | None = None
    ami: float | None = None
    cross_module_edge_share: float | None = Field(default=None, ge=0.0, le=1.0)
    conformance: float | None = Field(default=None, ge=0.0, le=1.0)
    violation_count: int = Field(default=0, ge=0)
    cycles: tuple[CycleSummary, ...] = ()


# --- design.classes (BE-12) -------------------------------------------------------------------------------


class ClassDesign(Model):
    class_id: NonEmptyStr
    """``sym:<lang>:<qualified_name>``."""
    file_path: NonEmptyStr
    span: CodeSpan
    wmc: int | None = Field(default=None, ge=0)
    atfd: int | None = Field(default=None, ge=0)
    tcc: float | None = Field(default=None, ge=0.0, le=1.0)
    lcom4: int | None = Field(default=None, ge=0)
    lcom4_components: tuple[tuple[str, ...], ...] = ()
    """Method names per connected component (basis for the class split)."""
    concerns: dict[str, tuple[LineSpan, ...]] = Field(default_factory=dict)
    """Concern tag (``persistence``, ``http``, …) → lines that indicate it."""
    responsibilities: tuple[str, ...] = ()
    is_god_class: bool = False


class ClassDesignTable(Model):
    """Artifact ``design.classes``."""

    classes: tuple[ClassDesign, ...]


# --- complexity.profile, duplication.clones, duplication.near (BE-13) -------------------------------------


class RiskBucket(Model):
    label: NonEmptyStr
    """E.g. ``1-10``, ``11-20``, ``21-50``, ``>50``."""
    lower: float
    upper: float | None
    code_lines: int = Field(ge=0)
    share: float = Field(ge=0.0, le=1.0)


class RiskProfile(Model):
    metric_id: NonEmptyStr
    """``unit_complexity``, ``unit_size``, ``cognitive_complexity``, ``indent_complexity`` (surrogate)."""
    entity_id: NonEmptyStr
    buckets: tuple[RiskBucket, ...]
    is_surrogate: bool = False
    """Indentation-based surrogate for tier ``universal`` (never mixed into the SIG profile)."""


class RiskProfiles(Model):
    """Artifact ``complexity.profile`` (SIG risk profiles, Heitlager et al. 2007)."""

    profiles: tuple[RiskProfile, ...]


class Clone(Model):
    id: NonEmptyStr
    instances: tuple[CodeSpan, ...] = Field(min_length=2)
    lines: int = Field(ge=1)
    tokens: int | None = Field(default=None, ge=0)


class CloneIndex(Model):
    """Artifact ``duplication.clones`` (jscpd)."""

    clones: tuple[Clone, ...]
    duplicated_line_share: float | None = Field(default=None, ge=0.0, le=1.0)
    tool: str = "jscpd"
    tool_version: str | None = None


class NearDuplicatePair(Model):
    a: CodeSpan
    b: CodeSpan
    a_function: str
    b_function: str
    jaccard: float = Field(ge=0.0, le=1.0)


class NearDuplicateIndex(Model):
    """Artifact ``duplication.near`` (MinHash/LSH on function level, BE-13)."""

    pairs: tuple[NearDuplicatePair, ...]
    threshold: float = Field(ge=0.0, le=1.0)
    functions_considered: int = Field(ge=0)
    rate_per_1000_functions: float | None = None


# --- evolution.* (BE-14) ----------------------------------------------------------------------------------


class Hotspot(Model):
    file_id: NonEmptyStr
    revisions: int = Field(ge=0)
    complexity: float = Field(ge=0.0)
    complexity_metric: Literal["ccn_sum", "nloc", "indent_complexity"]
    hotspot_score: float = Field(ge=0.0, le=1.0)
    rank: int = Field(ge=1)
    relative_churn: float | None = None
    is_candidate: bool
    """≥ 5 changes and in the upper quarter of both ranks [MVP]."""
    has_tests: bool | None = None


class HotspotTable(Model):
    """Artifact ``evolution.hotspots``."""

    window_days: int = Field(ge=1)
    hotspots: tuple[Hotspot, ...]
    pareto_code_share: float | None = Field(default=None, ge=0.0, le=1.0)
    pareto_change_share: float | None = Field(default=None, ge=0.0, le=1.0)
    """"x % des Codes ziehen y % der Änderungen an" (Tornhill)."""


class Calibration(Model):
    """Artifact ``evolution.calibration``: the hotspot metric validated against the repo's own bugfix
    history [POC]."""

    train_window: tuple[AwareDatetime, AwareDatetime]
    test_window: tuple[AwareDatetime, AwareDatetime]
    spearman_rho: float | None = None
    spearman_p: float | None = None
    precision_at_10: float | None = Field(default=None, ge=0.0, le=1.0)
    base_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    lift: float | None = None
    files_considered: int = Field(ge=0)
    bugfix_commits_in_test_window: int = Field(ge=0)


class SurvivalPoint(Model):
    days: int = Field(ge=0)
    survival: float = Field(ge=0.0, le=1.0)
    at_risk: int = Field(ge=0)


class SurvivalCurve(Model):
    cohort: NonEmptyStr
    """E.g. ``before_2025-03-01`` / ``after_2025-03-01`` or a month."""
    points: tuple[SurvivalPoint, ...]
    median_days: float | None = None


class SurvivalCurves(Model):
    """Artifact ``evolution.survival`` (Kaplan-Meier with right censoring)."""

    curves: tuple[SurvivalCurve, ...]
    logrank_p: float | None = None
    short_lived_share_14d: float | None = Field(default=None, ge=0.0, le=1.0)
    short_lived_share_28d: float | None = Field(default=None, ge=0.0, le=1.0)
    sample_files: int = Field(ge=0)


class MonthlyProcess(Model):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    commits: int = Field(ge=0)
    change_amplification_median: float | None = None
    change_amplification_p90: float | None = None
    change_entropy: float | None = Field(default=None, ge=0.0, le=1.0)
    rework_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    cross_module_commit_share: float | None = Field(default=None, ge=0.0, le=1.0)
    median_lines_per_commit: float | None = None
    median_files_per_commit: float | None = None
    large_commit_share: float | None = Field(default=None, ge=0.0, le=1.0)
    production_without_tests_share: float | None = Field(default=None, ge=0.0, le=1.0)
    bugfix_share: float | None = Field(default=None, ge=0.0, le=1.0)
    conventional_commit_share: float | None = Field(default=None, ge=0.0, le=1.0)
    test_coevolution: float | None = Field(default=None, ge=0.0, le=1.0)


class ProcessMetrics(Model):
    """Artifact ``evolution.process`` (monthly process series and commit shape)."""

    months: tuple[MonthlyProcess, ...]
    top_module_pairs: tuple[tuple[str, str, int], ...] = ()
    """Most frequent module pairs changed together: (module_a, module_b, commits)."""


# --- knowledge.summary (BE-15) ----------------------------------------------------------------------------


class ModuleKnowledge(Model):
    module_id: NonEmptyStr
    truck_factor: int | None = Field(default=None, ge=0)
    authors: int = Field(ge=0)
    top_author_share: float | None = Field(default=None, ge=0.0, le=1.0)
    knowledge_loss_share: float | None = Field(default=None, ge=0.0, le=1.0)


class KnowledgeSummary(Model):
    """Artifact ``knowledge.summary``."""

    truck_factor: int | None = Field(default=None, ge=0)
    knowledge_loss_share: float | None = Field(default=None, ge=0.0, le=1.0)
    congruence: float | None = Field(default=None, ge=0.0, le=1.0)
    """Socio-technical congruence (proxy, Cataldo et al. 2008)."""
    modules: tuple[ModuleKnowledge, ...] = ()
    inactive_days_threshold: int = Field(default=180, ge=1)


# --- quality.style, quality.lint (BE-16) ------------------------------------------------------------------


class StyleDeviation(Model):
    path: NonEmptyStr
    deviation_share: float = Field(ge=0.0, le=1.0)
    reasons: tuple[str, ...]
    """E.g. "indent: tabs statt spaces"."""


class LanguageStyle(Model):
    language: NonEmptyStr
    dominant: dict[str, str]
    """Dimension → dominant value (weighted by code lines)."""
    consistency: float = Field(ge=0.0, le=1.0)


class StyleProfile(Model):
    """Artifact ``quality.style``."""

    languages: tuple[LanguageStyle, ...]
    deviations: tuple[StyleDeviation, ...] = ()
    module_consistency: dict[str, float] = Field(default_factory=dict)
    convention_entropy: float | None = Field(default=None, ge=0.0, le=1.0)
    consistency: float | None = Field(default=None, ge=0.0, le=1.0)


class LintRuleCount(Model):
    tool: NonEmptyStr
    rule: NonEmptyStr
    severity: Severity
    count: int = Field(ge=0)


class LintSummary(Model):
    """Artifact ``quality.lint`` (baseline mode is the only mode valid for the timeline)."""

    mode: Literal["baseline", "repo_config"]
    tools: tuple[str, ...]
    tools_not_applicable: dict[str, str] = Field(default_factory=dict)
    """Tool → reason."""
    density_per_kloc: dict[Severity, float] = Field(default_factory=dict)
    top_rules: tuple[LintRuleCount, ...] = ()
    total: int = Field(ge=0)


# --- security.vulns (BE-18) -------------------------------------------------------------------------------

Reachability = Literal["declared", "imported", "symbol_reached"]


class Vulnerability(Model):
    osv_id: NonEmptyStr
    aliases: tuple[str, ...] = ()
    ecosystem: NonEmptyStr
    package: NonEmptyStr
    version: str | None = None
    fixed_versions: tuple[str, ...] = ()
    cvss: float | None = Field(default=None, ge=0.0, le=10.0)
    severity: Severity
    epss: float | None = Field(default=None, ge=0.0, le=1.0)
    kev: bool = False
    reachability: Reachability
    reachability_confidence: float = Field(ge=0.0, le=1.0)
    manifest: CodeSpan | None = None
    importers: tuple[CodeSpan, ...] = ()
    priority: float = Field(ge=0.0)


class VulnTable(Model):
    """Artifact ``security.vulns``."""

    vulnerabilities: tuple[Vulnerability, ...]
    data_snapshots: tuple[str, ...] = ()
    """IDs of the data snapshots used (OSV, EPSS, KEV), shown as "Datenstand"."""
    coverage_notes: tuple[str, ...] = ()


# --- contracts.dataflow (BE-19) ---------------------------------------------------------------------------

FlowLayer = Literal["entity", "repository", "service", "resource", "client", "ui"]


class FlowLayerFiles(Model):
    layer: FlowLayer
    files: tuple[str, ...] = Field(max_length=40)
    total: int = Field(ge=0)


class DataFlow(Model):
    entity_id: NonEmptyStr
    """The domain entity type the flow starts with (``sym:...``)."""
    entity_name: NonEmptyStr
    reach: int = Field(ge=0)
    layers: tuple[FlowLayerFiles, ...]
    endpoints: tuple[str, ...] = ()
    http_calls: tuple[str, ...] = ()
    entity_leaks: tuple[str, ...] = ()
    """Resource files that expose the entity in endpoint signatures (D5)."""
    layer_edges: dict[str, int] = Field(default_factory=dict)
    """``<from>-><to>`` → edge count."""


class DataFlowSet(Model):
    """Artifact ``contracts.dataflow``: sorted by reach, at most 60 flows."""

    flows: tuple[DataFlow, ...] = Field(max_length=60)
