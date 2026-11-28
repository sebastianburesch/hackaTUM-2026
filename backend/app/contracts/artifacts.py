"""Artifact catalog – the central contract between producer and consumer modules (Abschnitt 14).

Every key has exactly ONE producer step (per analysis kind) and ONE Pydantic type. Both are checked when an
artifact is written (``app/pipeline/artifacts.py``). The producer is derived from ``STEP_SPECS`` and the
mapping is verified at import time, so the catalog and the step manifest can never drift apart.

Pattern keys (``*``):
- ``findings/<step_id>`` → ``FindingList``, ``metrics/<step_id>`` → ``MetricTable`` (unique per step)
- ``view.graph.<level>.<scope_id>`` → ``GraphView``
- ``view.dimension.<dimension>`` → ``DimensionView``
- ``view.images.<image_id>`` → ``BinaryArtifact`` (PNG)
"""

import fnmatch
from dataclasses import dataclass

from pydantic import BaseModel

from app.contracts.stages import Scope
from app.contracts.steps import STEP_SPECS, SYSTEM_MERGED_KEYS, StepSpec
from app.domain.models.analysis import (
    Calibration,
    ClassDesignTable,
    CloneIndex,
    DataFlowSet,
    HotspotTable,
    KnowledgeSummary,
    LintSummary,
    NearDuplicateIndex,
    ProcessMetrics,
    RiskProfiles,
    StructureSummary,
    StyleProfile,
    SurvivalCurves,
    VulnTable,
)
from app.domain.models.architecture import ArchitectureModel
from app.domain.models.common import BinaryArtifact
from app.domain.models.contracts import ContractIndex, InfraIndex, SpecEndpoints
from app.domain.models.dependencies import DependencyInventory, ManifestIndex
from app.domain.models.findings import FindingList, RankedFingerprints, SnippetSet
from app.domain.models.graph import CodeGraph, ModulePartition
from app.domain.models.history import AuthorTable, CoChangeTable, CommitLog, OwnershipTable, RepoHead
from app.domain.models.inventory import FileInventory, RepoProfile
from app.domain.models.llm import (
    EvidencePacketSet,
    JudgeCandidates,
    JudgementSet,
    LlmPreviewSet,
    LlmRawSet,
    ModuleLabels,
)
from app.domain.models.measures import MeasureList, MeasurePlan, SimulatorPayload
from app.domain.models.metrics import MetricTable
from app.domain.models.parse import (
    DependencyEdges,
    ExternalUsage,
    FunctionComplexityTable,
    ImportCoverage,
    LocTable,
    ParseCoverage,
    UniversalIndex,
)
from app.domain.models.report import NarrativeBundle, Report
from app.domain.models.scores import ScoreSet
from app.domain.models.syntax import SyntaxIndex
from app.domain.models.system import SystemGraph
from app.domain.models.testing import TestInventory, TestSummary
from app.domain.models.timeline import DriftReport, SnapshotList, TimelineSeriesSet
from app.domain.models.views import (
    ArchitectureInsightsView,
    ArchitectureLayersView,
    ArchitectureStyleView,
    CareView,
    DataflowView,
    DependenciesView,
    DimensionView,
    FindingsIndexView,
    HotspotsView,
    LlmUsageView,
    MethodologyView,
    OverviewView,
    PlanView,
    QualityComplexityView,
    QualityLintView,
    QualityTestsView,
    SecurityView,
    SystemView,
    TeamView,
    TimelineView,
)
from app.domain.models.visual import CompactFileGraph, DsmView, GraphView, ImageSet, TreemapView


class Key:
    """Artifact key constants (use these instead of string literals)."""

    REPO_HEAD = "repo.head"
    REPO_SNAPSHOTS = "repo.snapshots"
    HISTORY_COMMITS = "history.commits"
    HISTORY_AUTHORS = "history.authors"
    INVENTORY_FILES = "inventory.files"
    REPO_PROFILE = "repo.profile"
    METRICS_LOC = "metrics.loc"
    UNIVERSAL_FILES = "universal.files"
    COMPLEXITY_FUNCTIONS = "complexity.functions"
    SYNTAX_FILES = "syntax.files"
    COVERAGE_PARSE = "coverage.parse"
    DEPS_INTERNAL = "deps.internal"
    DEPS_EXTERNAL_USAGE = "deps.external_usage"
    COVERAGE_IMPORTS = "coverage.imports"
    DEPS_INVENTORY = "deps.inventory"
    DEPS_MANIFESTS = "deps.manifests"
    TESTS_INVENTORY = "tests.inventory"
    CONTRACTS_SPECS = "contracts.specs"
    INFRA_SERVICES = "infra.services"
    MODEL_GRAPH = "model.graph"
    MODEL_MODULES = "model.modules"
    MODEL_ARCHITECTURE = "model.architecture"
    CONTRACTS_INDEX = "contracts.index"
    HISTORY_COCHANGE = "history.cochange"
    HISTORY_OWNERSHIP = "history.ownership"
    VIEW_DSM_MODULE = "view.dsm.module"
    VIEW_TREEMAP = "view.treemap"
    VIEW_FILEGRAPH = "view.filegraph"
    VIEW_IMAGES = "view.images"
    STRUCTURE_SUMMARY = "structure.summary"
    DESIGN_CLASSES = "design.classes"
    COMPLEXITY_PROFILE = "complexity.profile"
    DUPLICATION_CLONES = "duplication.clones"
    DUPLICATION_NEAR = "duplication.near"
    EVOLUTION_HOTSPOTS = "evolution.hotspots"
    EVOLUTION_CALIBRATION = "evolution.calibration"
    EVOLUTION_SURVIVAL = "evolution.survival"
    EVOLUTION_PROCESS = "evolution.process"
    KNOWLEDGE_SUMMARY = "knowledge.summary"
    QUALITY_STYLE = "quality.style"
    QUALITY_LINT = "quality.lint"
    TESTS_SUMMARY = "tests.summary"
    SECURITY_VULNS = "security.vulns"
    CONTRACTS_DATAFLOW = "contracts.dataflow"
    SCORES = "scores"
    FINDINGS_ALL = "findings.all"
    FINDINGS_SNIPPETS = "findings.snippets"
    FINDINGS_RANKED_INPUT = "findings.ranked_input"
    MEASURES_CANDIDATES = "measures.candidates"
    SIMULATOR_PAYLOAD = "simulator.payload"
    TIMELINE_SERIES = "timeline.series"
    TIMELINE_DRIFT = "timeline.drift"
    JUDGE_CANDIDATES = "judge.candidates"
    JUDGE_PACKETS = "judge.packets"
    JUDGE_RAW = "judge.raw"
    JUDGE_JUDGEMENTS = "judge.judgements"
    JUDGE_PREVIEWS = "judge.previews"
    JUDGE_MODULE_LABELS = "judge.module_labels"
    REPORT_TOP_FINDINGS = "report.top_findings"
    REPORT_PLAN = "report.plan"
    REPORT_NARRATIVE = "report.narrative"
    REPORT = "report"
    EXPORT_METRICS_PARQUET = "export.metrics_parquet"
    SYSTEM_GRAPH = "system.graph"
    VIEW_OVERVIEW = "view.overview"
    VIEW_FINDINGS_INDEX = "view.findings_index"
    VIEW_METHODOLOGY = "view.methodology"
    VIEW_ARCHITECTURE_STYLE = "view.architecture.style"
    VIEW_ARCHITECTURE_LAYERS = "view.architecture.layers"
    VIEW_ARCHITECTURE_INSIGHTS = "view.architecture.insights"
    VIEW_HOTSPOTS = "view.hotspots"
    VIEW_QUALITY_COMPLEXITY = "view.quality.complexity"
    VIEW_QUALITY_LINT = "view.quality.lint"
    VIEW_QUALITY_TESTS = "view.quality.tests"
    VIEW_CARE = "view.care"
    VIEW_SECURITY = "view.security"
    VIEW_TEAM = "view.team"
    VIEW_DEPENDENCIES = "view.dependencies"
    VIEW_DATAFLOW = "view.dataflow"
    VIEW_PLAN = "view.plan"
    VIEW_TIMELINE = "view.timeline"
    VIEW_SYSTEM = "view.system"
    VIEW_LLM_USAGE = "view.llm_usage"

    @staticmethod
    def findings(step_id: str) -> str:
        return f"findings/{step_id}"

    @staticmethod
    def metrics(step_id: str) -> str:
        return f"metrics/{step_id}"

    @staticmethod
    def dimension_view(dimension: str) -> str:
        return f"view.dimension.{dimension}"

    @staticmethod
    def image(image_id: str) -> str:
        return f"view.images.{image_id}"


ARTIFACT_TYPES: dict[str, type[BaseModel]] = {
    Key.REPO_HEAD: RepoHead,
    Key.REPO_SNAPSHOTS: SnapshotList,
    Key.HISTORY_COMMITS: CommitLog,
    Key.HISTORY_AUTHORS: AuthorTable,
    Key.INVENTORY_FILES: FileInventory,
    Key.REPO_PROFILE: RepoProfile,
    Key.METRICS_LOC: LocTable,
    Key.UNIVERSAL_FILES: UniversalIndex,
    Key.COMPLEXITY_FUNCTIONS: FunctionComplexityTable,
    Key.SYNTAX_FILES: SyntaxIndex,
    Key.COVERAGE_PARSE: ParseCoverage,
    Key.DEPS_INTERNAL: DependencyEdges,
    Key.DEPS_EXTERNAL_USAGE: ExternalUsage,
    Key.COVERAGE_IMPORTS: ImportCoverage,
    Key.DEPS_INVENTORY: DependencyInventory,
    Key.DEPS_MANIFESTS: ManifestIndex,
    Key.TESTS_INVENTORY: TestInventory,
    Key.CONTRACTS_SPECS: SpecEndpoints,
    Key.INFRA_SERVICES: InfraIndex,
    Key.MODEL_GRAPH: CodeGraph,
    Key.MODEL_MODULES: ModulePartition,
    Key.MODEL_ARCHITECTURE: ArchitectureModel,
    Key.CONTRACTS_INDEX: ContractIndex,
    Key.HISTORY_COCHANGE: CoChangeTable,
    Key.HISTORY_OWNERSHIP: OwnershipTable,
    "view.graph.*": GraphView,
    Key.VIEW_DSM_MODULE: DsmView,
    Key.VIEW_TREEMAP: TreemapView,
    Key.VIEW_FILEGRAPH: CompactFileGraph,
    Key.VIEW_IMAGES: ImageSet,
    "view.images.*": BinaryArtifact,
    "metrics/*": MetricTable,
    "findings/*": FindingList,
    Key.STRUCTURE_SUMMARY: StructureSummary,
    Key.DESIGN_CLASSES: ClassDesignTable,
    Key.COMPLEXITY_PROFILE: RiskProfiles,
    Key.DUPLICATION_CLONES: CloneIndex,
    Key.DUPLICATION_NEAR: NearDuplicateIndex,
    Key.EVOLUTION_HOTSPOTS: HotspotTable,
    Key.EVOLUTION_CALIBRATION: Calibration,
    Key.EVOLUTION_SURVIVAL: SurvivalCurves,
    Key.EVOLUTION_PROCESS: ProcessMetrics,
    Key.KNOWLEDGE_SUMMARY: KnowledgeSummary,
    Key.QUALITY_STYLE: StyleProfile,
    Key.QUALITY_LINT: LintSummary,
    Key.TESTS_SUMMARY: TestSummary,
    Key.SECURITY_VULNS: VulnTable,
    Key.CONTRACTS_DATAFLOW: DataFlowSet,
    Key.SCORES: ScoreSet,
    Key.FINDINGS_ALL: FindingList,
    Key.FINDINGS_SNIPPETS: SnippetSet,
    Key.FINDINGS_RANKED_INPUT: FindingList,
    Key.MEASURES_CANDIDATES: MeasureList,
    Key.SIMULATOR_PAYLOAD: SimulatorPayload,
    Key.TIMELINE_SERIES: TimelineSeriesSet,
    Key.TIMELINE_DRIFT: DriftReport,
    Key.JUDGE_CANDIDATES: JudgeCandidates,
    Key.JUDGE_PACKETS: EvidencePacketSet,
    Key.JUDGE_RAW: LlmRawSet,
    Key.JUDGE_JUDGEMENTS: JudgementSet,
    Key.JUDGE_PREVIEWS: LlmPreviewSet,
    Key.JUDGE_MODULE_LABELS: ModuleLabels,
    Key.REPORT_TOP_FINDINGS: RankedFingerprints,
    Key.REPORT_PLAN: MeasurePlan,
    Key.REPORT_NARRATIVE: NarrativeBundle,
    Key.REPORT: Report,
    Key.EXPORT_METRICS_PARQUET: BinaryArtifact,
    Key.SYSTEM_GRAPH: SystemGraph,
    Key.VIEW_OVERVIEW: OverviewView,
    Key.VIEW_FINDINGS_INDEX: FindingsIndexView,
    "view.dimension.*": DimensionView,
    Key.VIEW_METHODOLOGY: MethodologyView,
    Key.VIEW_ARCHITECTURE_STYLE: ArchitectureStyleView,
    Key.VIEW_ARCHITECTURE_LAYERS: ArchitectureLayersView,
    Key.VIEW_ARCHITECTURE_INSIGHTS: ArchitectureInsightsView,
    Key.VIEW_HOTSPOTS: HotspotsView,
    Key.VIEW_QUALITY_COMPLEXITY: QualityComplexityView,
    Key.VIEW_QUALITY_LINT: QualityLintView,
    Key.VIEW_QUALITY_TESTS: QualityTestsView,
    Key.VIEW_CARE: CareView,
    Key.VIEW_SECURITY: SecurityView,
    Key.VIEW_TEAM: TeamView,
    Key.VIEW_DEPENDENCIES: DependenciesView,
    Key.VIEW_DATAFLOW: DataflowView,
    Key.VIEW_PLAN: PlanView,
    Key.VIEW_TIMELINE: TimelineView,
    Key.VIEW_SYSTEM: SystemView,
    Key.VIEW_LLM_USAGE: LlmUsageView,
}

PER_STEP_PATTERNS = ("findings/*", "metrics/*")
"""Patterns whose producer is the step named in the key itself."""

BINARY_KEYS = frozenset({Key.EXPORT_METRICS_PARQUET, "view.images.*"})


@dataclass(frozen=True)
class ArtifactSpec:
    key: str
    """Exact key or pattern."""
    type: type[BaseModel]
    producer: str | None
    """Producing step in repo analyses (``None`` for per-step patterns)."""
    system_producer: str | None
    """Producing step in system analyses (``system.merge`` for merged keys, else same as ``producer``)."""
    scope: Scope | None
    is_pattern: bool

    @property
    def is_binary(self) -> bool:
        return self.key in BINARY_KEYS


def _producers() -> dict[str, list[StepSpec]]:
    result: dict[str, list[StepSpec]] = {}
    for spec in STEP_SPECS:
        for key in spec.provides:
            result.setdefault(key, []).append(spec)
    return result


def _build_catalog() -> dict[str, ArtifactSpec]:
    producers = _producers()
    catalog: dict[str, ArtifactSpec] = {}
    for key, model in ARTIFACT_TYPES.items():
        if key in PER_STEP_PATTERNS:
            catalog[key] = ArtifactSpec(key, model, None, None, None, True)
            continue
        steps = producers.get(key, [])
        repo_steps = [s for s in steps if "repo" in s.analysis_kinds]
        system_steps = [s for s in steps if "system" in s.analysis_kinds]
        if len(repo_steps) > 1 or len(system_steps) > 1:
            raise RuntimeError(f"artifact {key!r} has more than one producer per analysis kind")
        if not repo_steps and not system_steps:
            raise RuntimeError(f"artifact {key!r} has no producer in STEP_SPECS")
        repo = repo_steps[0] if repo_steps else None
        system = system_steps[0] if system_steps else None
        producer = repo or system
        scope = producer.scope if producer is not None else None
        catalog[key] = ArtifactSpec(
            key,
            model,
            repo.id if repo else None,
            system.id if system else None,
            scope,
            "*" in key,
        )
    for key, steps in producers.items():
        if key.startswith(("findings/", "metrics/")):
            owner = key.split("/", 1)[1]
            if [s.id for s in steps] != [owner]:
                raise RuntimeError(f"{key!r} must be provided by step {owner!r} only")
            continue
        if key not in catalog:
            raise RuntimeError(
                f"step(s) {[s.id for s in steps]} provide {key!r} which is not in ARTIFACT_TYPES"
            )
    for key in SYSTEM_MERGED_KEYS:
        if catalog[key].system_producer != "system.merge":
            raise RuntimeError(f"{key!r} must be produced by system.merge in system analyses")
    return catalog


ARTIFACT_CATALOG: dict[str, ArtifactSpec] = _build_catalog()


def spec_for(key: str) -> ArtifactSpec:
    """Catalog entry for an exact key, resolving patterns (``view.graph.module.repo:`` → ``view.graph.*``)."""
    exact = ARTIFACT_CATALOG.get(key)
    if exact is not None:
        return exact
    for pattern, spec in ARTIFACT_CATALOG.items():
        if spec.is_pattern and fnmatch.fnmatchcase(key, pattern):
            return spec
    raise KeyError(f"unknown artifact key {key!r} (not in the artifact catalog, Abschnitt 14)")


def type_for(key: str) -> type[BaseModel]:
    return spec_for(key).type


def matches(key: str, pattern: str) -> bool:
    """Glob match for ``requires`` such as ``findings/*`` or ``metrics/analyze.lint.*``."""
    return fnmatch.fnmatchcase(key, pattern)


def producer_of(key: str, analysis_kind: str) -> str:
    """Step ID that must produce ``key`` for the given analysis kind."""
    spec = spec_for(key)
    if spec.key in PER_STEP_PATTERNS:
        return key.split("/", 1)[1]
    producer = spec.system_producer if analysis_kind == "system" else spec.producer
    if producer is None:
        raise KeyError(f"{key!r} has no producer in {analysis_kind} analyses")
    return producer
