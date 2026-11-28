"""View models of the UI (Abschnitt 14.3). Every analysis module produces the view models of its page
itself (stage 7, ``explain.view.<name>``); the API passes them through ``GET /analyses/{aid}/views/{key}``.

Design rules for all views: values carry their context (percentile, threshold, source), ``None`` means
"not determinable" (rendered as "–" with reason), every item links via entity IDs or fingerprints.
"""

from typing import Literal

from pydantic import AwareDatetime, Field

from app.domain.models.analysis import LintRuleCount, ModuleKnowledge, Vulnerability
from app.domain.models.common import (
    CodeSpan,
    Dimension,
    Direction,
    Effort,
    Model,
    NonEmptyStr,
    Provenance,
    Severity,
)
from app.domain.models.contracts import ContractEndpoint
from app.domain.models.dependencies import Package
from app.domain.models.findings import Finding, Judgement
from app.domain.models.llm import LlmPreview, LlmUsageSummary
from app.domain.models.metrics import MetricDef
from app.domain.models.report import CoverageSummary, DataSnapshotRef, ExecutiveSummary, Ref
from app.domain.models.scores import DimensionScore, GradeImpact, OverallScore, SubRating
from app.domain.models.system import SystemConnection, SystemRepo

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


# --- BE-24: overview, findings index, dimensions ----------------------------------------------------------


class LastCommit(Model):
    """Static facts about the analysed commit (FE-02)."""

    sha: NonEmptyStr
    date: AwareDatetime
    """Committer date."""
    author: str | None = None
    """Display name, never an e-mail address."""
    message: str | None = None
    """Subject line."""
    ref: str | None = None
    files_changed: int | None = Field(default=None, ge=0)
    lines_added: int | None = Field(default=None, ge=0)
    lines_deleted: int | None = Field(default=None, ge=0)
    commit_count: int | None = Field(default=None, ge=1)
    """Commits in the history up to this commit."""
    url: str | None = None
    """Commit page at the hosting provider."""


class MetricContribution(Model):
    """One metric of a dimension score: how the dimension score is aggregated (FE-02)."""

    metric_id: NonEmptyStr
    name: NonEmptyStr
    one_liner: str | None = None
    definition: str | None = None
    unit: str | None = None
    direction: Direction | None = None
    value: float | None = None
    """Raw metric value; ``None`` = not determinable (lowers the confidence, never counted as 0)."""
    score: float | None = Field(default=None, ge=0.0, le=100.0)
    """The metric's rating on the 0–100 scale."""
    weight: float = Field(ge=0.0)
    """Relative weight inside the dimension (the weights of the rated metrics sum to 1)."""


class DimensionSummary(Model):
    dimension: Dimension
    score: float | None = Field(default=None, ge=0.0, le=100.0)
    confidence: float = Field(ge=0.0, le=1.0)
    weight: float = Field(ge=0.0)
    """Weight of the dimension in the overall score."""
    metrics: tuple[MetricContribution, ...] = ()


class HistoryPoint(Model):
    sha: NonEmptyStr
    date: AwareDatetime
    value: float | None
    """``None`` = not determinable at this snapshot (a gap, never 0)."""


class OverviewHistory(Model):
    """Series over the analysed snapshots (oldest first, HEAD last)."""

    overall: tuple[HistoryPoint, ...] = ()
    dimensions: dict[Dimension, tuple[HistoryPoint, ...]] = Field(default_factory=dict)
    drift_score: tuple[HistoryPoint, ...] = ()
    """Share (0–100) of the tracked metrics that are worse than their baseline band (BE-25)."""
    cognitive_complexity: tuple[HistoryPoint, ...] = ()
    """Mean cognitive complexity per function."""
    cutoff_date: AwareDatetime | None = None


class OverviewView(Model):
    """``view.overview`` (FE-02): score, summary, the analysed commit, the six dimensions and their history."""

    overall: OverallScore
    summary: ExecutiveSummary
    last_commit: LastCommit
    dimensions: tuple[DimensionSummary, ...]
    history: OverviewHistory = Field(default_factory=OverviewHistory)
    coverage: CoverageSummary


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


# --- BE-10 / BE-11: architecture --------------------------------------------------------------------------


class StyleBanner(Model):
    style: NonEmptyStr
    confidence: float = Field(ge=0.0, le=1.0)
    alternatives: tuple[tuple[str, float], ...] = ()
    why: str
    rule_source: NonEmptyStr


class StylePoint(Model):
    """Best-matching architecture template at one snapshot."""

    sha: NonEmptyStr
    date: AwareDatetime
    style: NonEmptyStr
    confidence: float = Field(ge=0.0, le=1.0)
    runner_up: str | None = None
    runner_up_fit: float | None = Field(default=None, ge=0.0, le=1.0)


class ArchitectureStyleView(Model):
    """``view.architecture.style`` (BE-10)."""

    banner: StyleBanner
    explicit_configs: tuple[str, ...] = ()
    history: tuple[StylePoint, ...] = ()
    """Most confident template over the analysed snapshots (oldest first, HEAD last)."""


class LayerBand(Model):
    layer: NonEmptyStr
    modules: tuple[str, ...]
    file_count: int = Field(ge=0)
    violations_out: int = Field(ge=0)


class ArchitectureLayersView(Model):
    """``view.architecture.layers`` (BE-10)."""

    layers: tuple[LayerBand, ...]
    violation_finding_fingerprints: tuple[str, ...] = ()


# --- BE-13/14/16/17: hotspots and quality -----------------------------------------------------------------


class HotspotFile(Model):
    file_id: NonEmptyStr
    revisions: int | None = Field(default=None, ge=0)
    """Changes in the history window; ``None`` = not among the ranked changed files."""
    complexity: float | None = Field(default=None, ge=0.0)
    complexity_metric: Literal["ccn_sum", "nloc", "indent_complexity"] | None = None


class HotspotsView(Model):
    """``view.hotspots`` (BE-14): change hotspots and complexity hotspots, each with a concentration statement."""

    files: tuple[HotspotFile, ...]
    window_days: int = Field(ge=1)
    pareto_code_share: float | None = Field(default=None, ge=0.0, le=1.0)
    pareto_change_share: float | None = Field(default=None, ge=0.0, le=1.0)
    pareto_statement: str | None = None
    """E.g. "12% of the code attracts 80% of all changes in the last 365 days." (Tornhill)."""
    complexity_file_share: float | None = Field(default=None, ge=0.0, le=1.0)
    complexity_share: float | None = Field(default=None, ge=0.0, le=1.0)
    """"x % of the files hold y % of the complexity"."""


class CloneView(Model):
    id: NonEmptyStr
    lines: int = Field(ge=1)
    tokens: int | None = Field(default=None, ge=0)
    instances: tuple[CodeSpan, ...] = Field(min_length=2)
    finding_fingerprint: str | None = None


class QualityComplexityView(Model):
    """``view.quality.complexity`` (BE-13): duplication."""

    duplicated_line_share: float | None = Field(default=None, ge=0.0, le=1.0)
    clone_count: int = Field(default=0, ge=0)
    clones: tuple[CloneView, ...] = ()
    """Largest clones first."""


class QualityLintView(Model):
    """``view.quality.lint`` (BE-16): lint results and style consistency."""

    mode: Literal["baseline", "repo_config"]
    lint_density_per_kloc: float | None = None
    """All lint hits per 1000 code lines; ``density_per_kloc`` splits it by severity."""
    density_per_kloc: dict[Severity, float] = Field(default_factory=dict)
    rules: tuple[LintRuleCount, ...] = ()
    tools: tuple[str, ...] = ()
    tools_not_applicable: dict[str, str] = Field(default_factory=dict)
    style_consistency: float | None = Field(default=None, ge=0.0, le=1.0)


class QualityTestsView(Model):
    """``view.quality.tests`` (BE-17). Static test referencing is never called "Coverage" (2.5)."""

    test_ratio: float | None = None
    coevolution: float | None = None
    """Share of production changes that came with a test change in the same commit."""
    static_reference_share: float | None = None
    static_reference_2hop_share: float | None = None
    modules: tuple[EntityRow, ...] = ()


class DeadCodeCandidate(Model):
    """One file that looks unused (``MNT-001`` is a candidate finding: please verify before deleting)."""

    fingerprint: NonEmptyStr
    """The module-level ``MNT-001`` finding the file belongs to."""
    entity_id: NonEmptyStr
    name: NonEmptyStr
    module: str | None = None
    span: CodeSpan | None = None
    lines: int | None = Field(default=None, ge=0)
    reason: str
    confidence: float = Field(ge=0.0, le=1.0)


class QualityMaintenanceView(Model):
    """``view.quality.maintenance`` (BE-16): rework, cross-module commits and dead-code candidates."""

    rework_rate: float | None = None
    cross_module_commit_share: float | None = None
    dead_code: tuple[DeadCodeCandidate, ...] = ()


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


class OutdatedDependency(Model):
    entity_id: NonEmptyStr
    name: NonEmptyStr
    major_lag: int = Field(ge=0)
    manifest_path: str | None = None
    manifest_line: int | None = None


class DependenciesView(Model):
    """``view.dependencies`` (BE-08)."""

    packages: tuple[Package, ...]
    outdated: tuple[OutdatedDependency, ...] = ()
    """Direct dependencies that lag at least two major versions behind (from ``DEP-001``), worst first."""
    outdated_share: float | None = None
    mean_major_lag: float | None = None
    data_snapshots: tuple[DataSnapshotRef, ...] = ()


# --- BE-19 / BE-27 / BE-23 ----------------------------------------------------------------


class DataflowEntry(Model):
    entity_id: NonEmptyStr
    entity_name: NonEmptyStr
    reach: int = Field(ge=0)
    layers: dict[str, tuple[str, ...]]
    endpoints: tuple[ContractEndpoint, ...] = ()


class DataflowView(Model):
    """``view.dataflow`` (BE-19)."""

    flows: tuple[DataflowEntry, ...]


class SystemView(Model):
    """``view.system`` (BE-27). Also used for monorepo sub-systems."""

    repos: tuple[SystemRepo, ...]
    connections: tuple[SystemConnection, ...]
    findings: tuple[FindingCardData, ...] = ()
    is_monorepo: bool = False


class SuggestedAction(Model):
    """One action the team should take; several findings can belong to one action (FE-12 "Findings & Actions")."""

    id: NonEmptyStr
    title: NonEmptyStr
    description: str
    finding_fingerprints: tuple[str, ...] = Field(min_length=1)
    effort: Effort | None = None
    dimension: Dimension | None = None


class ActionsView(Model):
    """``view.actions`` (BE-23) and ``POST /analyses/{aid}/actions``: the top actions derived from the most relevant
    findings (ranked order). Written by the LLM; without an LLM (or on an invalid answer) the findings are grouped by
    their fix pattern."""

    actions: tuple[SuggestedAction, ...] = Field(max_length=5)
    findings_considered: int = Field(ge=0)
    limit: int | None = Field(default=None, ge=1)
    """Number of findings handed to the LLM (most relevant first); ``None`` = all."""
    provenance: Provenance
    model: str | None = None


class FindingAction(Model):
    """``POST /analyses/{aid}/findings/{fp}/action``: a concrete action for one finding."""

    fingerprint: NonEmptyStr
    title: NonEmptyStr
    steps: tuple[str, ...] = ()
    provenance: Provenance
    model: str | None = None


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
