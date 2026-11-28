"""The report (Abschnitt 11.2) – the byte-identical, deterministic result of an analysis."""

from typing import Literal

from pydantic import AwareDatetime, Field

from app.domain.models.common import AnalysisKind, Dimension, Model, NonEmptyStr, Provenance, Tier
from app.domain.models.llm import LlmUsageSummary
from app.domain.models.measures import MeasurePlan
from app.domain.models.scores import DimensionScore, OverallScore


class ReportRepo(Model):
    key: str
    """Repository key; ``""`` for single-repo analyses without key."""
    url: str
    host: str
    owner: str
    name: str
    commit_sha: NonEmptyStr
    commit_date: AwareDatetime
    ref: str | None = None


class DataSnapshotRef(Model):
    id: NonEmptyStr
    source: NonEmptyStr
    fetched_at: AwareDatetime
    content_hash: NonEmptyStr


class LanguageCoverage(Model):
    language: NonEmptyStr
    tier: Tier
    files: int = Field(ge=0)
    code_lines: int | None = Field(default=None, ge=0)


class StepGap(Model):
    step_id: NonEmptyStr
    module_id: NonEmptyStr
    status: Literal["failed", "not_applicable", "skipped", "stubbed", "reduced"]
    reason: str


class CoverageSummary(Model):
    languages: tuple[LanguageCoverage, ...] = ()
    import_resolution_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    gaps: tuple[StepGap, ...] = ()
    stubbed_keys: tuple[str, ...] = ()
    """Artifact keys produced by fixture stubs (development mode). Non-empty = NOT a real analysis."""
    missing_repos: tuple[str, ...] = ()


class Robustness(Model):
    top10_jaccard: float = Field(ge=0.0, le=1.0)
    report_hash_equal: bool
    checked_at: AwareDatetime
    reference_analysis_id: NonEmptyStr


class ReportMeta(Model):
    product_name: NonEmptyStr
    kind: AnalysisKind
    repos: tuple[ReportRepo, ...]
    head_date: AwareDatetime
    """``ctx.clock.now()``: committer date of HEAD (system: newest HEAD)."""
    config_hash: NonEmptyStr
    pipeline_version: NonEmptyStr
    tool_versions: dict[str, str] = Field(default_factory=dict)
    data_snapshots: tuple[DataSnapshotRef, ...] = ()
    coverage: CoverageSummary = Field(default_factory=CoverageSummary)
    robustness: Robustness | None = None
    """Filled from ``analyses.robustness`` by the API; never part of the hashed report content."""
    llm_usage: LlmUsageSummary
    locale: str = "de"


class StyleAlternative(Model):
    style: NonEmptyStr
    fit: float = Field(ge=0.0, le=1.0)


class ArchitectureSummary(Model):
    style: NonEmptyStr
    confidence: float = Field(ge=0.0, le=1.0)
    alternatives: tuple[StyleAlternative, ...] = ()
    layers: tuple[str, ...] = ()
    module_count: int = Field(default=0, ge=0)


RefKind = Literal["dimension", "finding", "calibration", "metric", "measure", "module", "view"]


class Ref(Model):
    kind: RefKind
    id: NonEmptyStr


class NarrativeSection(Model):
    id: NonEmptyStr
    title: str
    text: str
    provenance: Provenance
    refs: tuple[Ref, ...] = ()


class Narrative(Model):
    sections: tuple[NarrativeSection, ...]


class RefSentence(Model):
    text: NonEmptyStr
    refs: tuple[Ref, ...] = Field(min_length=1)
    """Every management-summary sentence carries at least one valid reference [POC]."""


class ManagementSummary(Model):
    sentences: tuple[RefSentence, ...] = Field(max_length=3)
    provenance: Provenance = Provenance.TEMPLATE


class NarrativeBundle(Model):
    """Artifact ``report.narrative``."""

    narrative: Narrative
    management_summary: ManagementSummary


class CalibrationSummary(Model):
    precision_at_10: float | None = None
    lift: float | None = None
    spearman_rho: float | None = None
    statement: str


class ViewRefs(Model):
    keys: tuple[str, ...]
    """Keys of the view-model artifacts available for this analysis (sorted)."""


class Report(Model):
    """Artifact ``report``."""

    meta: ReportMeta
    overall: OverallScore
    dimensions: tuple[DimensionScore, ...]
    top_findings: tuple[str, ...]
    """Fingerprints, already ranked."""
    plan: MeasurePlan
    architecture: ArchitectureSummary
    narrative: Narrative
    management_summary: ManagementSummary
    calibration: CalibrationSummary | None = None
    views: ViewRefs

    def dimension(self, dim: Dimension) -> DimensionScore:
        return next(d for d in self.dimensions if d.dimension is dim)
