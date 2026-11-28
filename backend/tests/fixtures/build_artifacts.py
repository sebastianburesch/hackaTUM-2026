"""Builds the hand-made fixture artifacts (Abschnitt 18.2) for every key of the artifact catalog:
``tests/fixtures/artifacts/<set>/<key>.json`` for the sets ``layered-java``, ``fullstack-backend``,
``fullstack-frontend`` and ``fullstack-system``.

Everything is derived from the real fixture repos (line numbers of imports, endpoints, classes match the files)
and built with the real backbone building blocks (FindingBuilder, algorithms, grading, link provider), so the
fixtures obey the same contracts as real producers. The integrator replaces them with real outputs later
(``make fixtures``); consumer tests must stay green.

Usage: ``python -m tests.fixtures.build_artifacts [--check]``
"""

import io
import posixpath
import re
import shutil
import struct
import sys
import tempfile
import zlib
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel

from app.adapters.links.providers import RepoLinkProvider, RepoLocation
from app.contracts.artifacts import Key
from app.contracts.steps import STEP_SPEC_BY_ID, STEP_SPECS, SYSTEM_MERGED_KEYS
from app.domain.algorithms import community, ownership, similarity, stats
from app.domain.algorithms import graph as galg
from app.domain.algorithms.ranks import RankItem, bundle_by_node, diversify
from app.domain.canonical import canonical_json
from app.domain.fingerprint import code_anchor, contract_anchor, grouped_anchor, normalize_code_line
from app.domain.grading import score
from app.domain.ids import author_id, dir_id, endpoint_id, file_id, module_id, symbol_id, topic_id
from app.domain.models import analysis as an
from app.domain.models import views as v
from app.domain.models.architecture import ArchitectureModel, LayerRule, ModuleApi, ModuleRole, StyleCandidate
from app.domain.models.common import (
    PRODUCT_NAME,
    BinaryArtifact,
    CodeSpan,
    Dimension,
    Effort,
    Grade,
    Layer,
    LineSpan,
    Provenance,
    Severity,
    SourceRef,
    Tier,
)
from app.domain.models.contracts import (
    ConfigUrl,
    ContractCall,
    ContractEndpoint,
    ContractIndex,
    ContractMatch,
    Endpoint,
    HttpCall,
    InfraIndex,
    InfraService,
    MessageRef,
    SpecEndpoint,
    SpecEndpoints,
    SpecFile,
    TopicInfo,
    normalize_route,
    route_segments,
)
from app.domain.models.dependencies import (
    DeclaredDependency,
    DependencyInventory,
    Manifest,
    ManifestIndex,
    Package,
)
from app.domain.models.facts import Fact, FactContext
from app.domain.models.findings import (
    Finding,
    FindingLinks,
    FindingList,
    Judgement,
    RankedEntry,
    RankedFingerprints,
    Snippet,
    SnippetSet,
    SpanLink,
)
from app.domain.models.graph import (
    CodeGraph,
    Edge,
    EdgeKind,
    Entity,
    EntityKind,
    MisplacedCandidate,
    ModuleInfo,
    ModulePartition,
)
from app.domain.models.history import (
    AuthorInfo,
    AuthorTable,
    CoChangePair,
    CoChangeTable,
    CommitLog,
    CommitRecord,
    FileAuthorship,
    FileChange,
    FileOwnership,
    OwnershipTable,
    RepoHead,
    Trailer,
)
from app.domain.models.inventory import (
    DeclaredStandard,
    FileClass,
    FileInventory,
    InventoryFile,
    LanguageShare,
    RepoProfile,
    SourceRole,
    Subsystem,
)
from app.domain.models.llm import (
    EvidenceFact,
    EvidencePacket,
    EvidencePacketSet,
    EvidenceSnippet,
    JudgeCandidates,
    JudgementSet,
    LlmPreview,
    LlmPreviewSet,
    LlmRawResult,
    LlmRawSet,
    LlmUsageSummary,
    ModuleLabel,
    ModuleLabels,
)
from app.domain.models.measures import (
    MatrixPoint,
    Measure,
    MeasureAction,
    MeasureList,
    MeasurePlan,
    MeasureType,
    PlanStep,
    SimCandidate,
    SimMetrics,
    SimScenario,
    SimulatorPayload,
)
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.parse import (
    DependencyEdges,
    ExternalPackageUsage,
    ExternalUsage,
    FunctionComplexity,
    FunctionComplexityTable,
    ImportCoverage,
    ImportCoverageRow,
    LocEntry,
    LocTable,
    ParseCoverage,
    ResolutionStatus,
    ResolvedImport,
    StyleFingerprint,
    TierCoverage,
    UniversalFile,
    UniversalFunction,
    UniversalIndex,
    resolution_rate,
)
from app.domain.models.report import (
    ArchitectureSummary,
    CalibrationSummary,
    CoverageSummary,
    LanguageCoverage,
    ManagementSummary,
    Narrative,
    NarrativeBundle,
    NarrativeSection,
    Ref,
    RefSentence,
    Report,
    ReportMeta,
    ReportRepo,
    StyleAlternative,
    ViewRefs,
)
from app.domain.models.scores import GradeImpact, ScoringInput, Trend
from app.domain.models.syntax import (
    Capability,
    FieldDecl,
    FunctionDecl,
    IdentKind,
    ImportRef,
    SignatureRef,
    SyntaxFile,
    SyntaxIndex,
    TypeDecl,
    TypeKind,
)
from app.domain.models.system import ConnectionItem, ConnectionKind, SystemConnection, SystemGraph, SystemRepo
from app.domain.models.testing import ModuleTestStats, TestFile, TestInventory, TestSummary
from app.domain.models.timeline import (
    ApiStability,
    BaselineBand,
    DriftReport,
    EventMarker,
    MetricDrift,
    ModuleDrift,
    SeriesPoint,
    SnapshotList,
    SnapshotRef,
    TimelineSeries,
    TimelineSeriesSet,
)
from app.domain.models.visual import (
    CoChangePartner,
    CompactFileGraph,
    DsmCell,
    DsmView,
    GraphNode,
    GraphView,
    GraphViewEdge,
    ImageRef,
    ImageSet,
    TreemapNode,
    TreemapView,
    graph_view_key,
)
from app.domain.priority import PriorityInput, finding_priority
from app.pipeline.config import load_pipeline_config
from app.pipeline.findings import FindingBuilderFactory, production_weight_for
from app.pipeline.rules import load_non_production_filter, load_rule_catalog
from app.pipeline.stubs import key_to_filename
from tests.fixtures.fixture_facts import FileFacts, RepoFacts, load_repo
from tests.fixtures.make_repos import all_specs as all_repo_specs
from tests.fixtures.make_repos import build_repo

BACKEND = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "artifacts"
FIXTURE_VERSION = "fixture-1"
CUTOFF = datetime(2025, 3, 1, tzinfo=UTC)
CATALOG = load_rule_catalog(BACKEND / "rules")
FILTER = load_non_production_filter(BACKEND / "rules")
CONFIG = load_pipeline_config(BACKEND / "pipeline.yaml")

SETS: dict[str, tuple[tuple[str, str], ...]] = {
    "layered-java": (("", "layered-java"),),
    "fullstack-backend": (("", "fullstack-backend"),),
    "fullstack-frontend": (("", "fullstack-frontend"),),
    "fullstack-system": (("backend", "fullstack-backend"), ("frontend", "fullstack-frontend")),
}
RATINGS: dict[str, dict[str, float]] = {
    "layered-java": {
        "modularity": 2.2,
        "analysability": 3.1,
        "modifiability": 3.4,
        "testability": 2.0,
        "security": 4.6,
        "knowledge": 3.0,
    },
    "fullstack-backend": {
        "modularity": 3.8,
        "analysability": 4.2,
        "modifiability": 4.0,
        "testability": 1.6,
        "security": 4.4,
        "knowledge": 2.6,
    },
    "fullstack-frontend": {
        "modularity": 3.6,
        "analysability": 4.3,
        "modifiability": 3.9,
        "testability": 1.4,
        "security": 4.5,
        "knowledge": 2.4,
    },
    "fullstack-system": {
        "modularity": 2.9,
        "analysability": 4.2,
        "modifiability": 3.6,
        "testability": 1.5,
        "security": 4.3,
        "knowledge": 2.5,
    },
}
GRADE_LABELS = {
    Grade.A: "Sehr gut",
    Grade.B: "Gut",
    Grade.C: "Befriedigend",
    Grade.D: "Ausreichend",
    Grade.E: "Mangelhaft",
}


def source(step_id: str, tool: str | None = None) -> SourceRef:
    return SourceRef(
        step_id=step_id, step_version=FIXTURE_VERSION, module_id=STEP_SPEC_BY_ID[step_id].module_id, tool=tool
    )


class _Step:
    def __init__(self, step_id: str) -> None:
        self.id = step_id
        self.module_id = STEP_SPEC_BY_ID[step_id].module_id


def tiny_png(width: int = 2, height: int = 2) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\xff\xff\xff" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def _ccn(lines: list[str]) -> int:
    text = "\n".join(lines)
    return 1 + len(re.findall(r"\b(if|for|while|case|catch)\b|&&|\|\||\?(?!\.)", text))


def _nesting(lines: list[str]) -> int:
    depth = best = 0
    for line in lines:
        depth += line.count("{") - line.count("}")
        best = max(best, depth)
    return max(0, best - 1)


class SetBuilder:
    """Builds all artifacts of one fixture set (repo or system)."""

    def __init__(self, name: str, repos: list[tuple[str, RepoFacts]]) -> None:
        self.name = name
        self.system = len(repos) > 1
        self.repos = repos
        self.kind = "system" if self.system else "repo"
        self.files: dict[str, FileFacts] = {}
        self.repo_of: dict[str, str] = {}
        self.sha_of_repo = {key: facts.head for key, facts in repos}
        for key, facts in repos:
            for path, file in facts.files.items():
                full = f"{key}/{path}" if self.system else path
                self.files[full] = file
                self.repo_of[full] = key
        newest = max(repos, key=lambda r: r[1].head_date)[1]
        self.head_sha = newest.head
        self.head_date = newest.head_date
        self.out: dict[str, BaseModel] = {}
        self.links = RepoLinkProvider(
            {key: RepoLocation("github.com", "reposcope-fixtures", facts.name) for key, facts in repos}
        )
        self.factory = FindingBuilderFactory(CATALOG, FILTER, self.kind)

    # ------------------------------------------------------------------ helpers
    def span(self, path: str, start: int, end: int | None = None) -> CodeSpan:
        key = self.repo_of[path]
        return CodeSpan(
            repo=key, path=path, start_line=start, end_line=end or start, commit_sha=self.sha_of_repo[key]
        )

    def put(self, key: str, model: BaseModel) -> None:
        if key in self.out:
            raise ValueError(f"{self.name}: {key} built twice")
        self.out[key] = model

    def module_name(self, path: str) -> str | None:
        file = self.files[path]
        rel = path.split("/", 1)[1] if self.system else path
        if file.language == "java" and file.package:
            parts = file.package.split(".")
            return parts[3] if len(parts) > 3 else "app"
        if file.language == "typescript":
            if rel.startswith("src/app/"):
                return rel.split("/")[2]
            if rel.startswith("src/"):
                return rel.split("/")[1]
            return rel.split("/")[0]
        return None

    def module_of(self, path: str) -> str | None:
        name = self.module_name(path)
        if name is None:
            return None
        return module_id(name, self.repo_of[path]) if self.system else module_id(name)

    def analyzed(self) -> list[str]:
        return [p for p, f in self.files.items() if f.is_source]

    def file_class(self, path: str) -> FileClass:
        file = self.files[path]
        if file.is_source:
            return FileClass.TEST if file.is_test else FileClass.SOURCE
        if file.language == "markdown":
            return FileClass.DOCS
        if file.language in ("json", "yaml", "xml") or posixpath.basename(path) in (".gitignore",):
            return FileClass.CONFIG
        if file.language == "css":
            return FileClass.ASSET
        return FileClass.CONFIG

    def repo_entity(self, key: str) -> str:
        return f"repo:{key}"

    # ------------------------------------------------------------------ stage 1
    def stage1(self) -> None:
        commits: list[CommitRecord] = []
        authors: dict[str, dict[str, Any]] = {}
        for key, facts in self.repos:
            for record in facts.commits:
                meta = record.meta
                aid = author_id(meta.author_email)
                is_bot = "[bot]" in meta.author_name
                paths = [f"{key}/{f.path}" if self.system else f.path for f in record.files]
                commits.append(
                    CommitRecord(
                        sha=meta.sha,
                        parents=meta.parents,
                        author_id=aid,
                        author_date=meta.author_date,
                        committer_date=meta.committer_date,
                        subject=meta.subject,
                        trailers=tuple(Trailer(key=t.key, value=t.value) for t in meta.trailers),
                        files=tuple(
                            FileChange(
                                path=p,
                                added=f.added,
                                deleted=f.deleted,
                                old_path=(
                                    f"{key}/{f.old_path}" if self.system and f.old_path else f.old_path
                                ),
                            )
                            for p, f in zip(paths, record.files, strict=True)
                        ),
                        is_bot=is_bot,
                        is_merge=len(meta.parents) > 1,
                        is_mass_change=len(record.files) > 100,
                        is_bugfix=bool(
                            re.search(
                                r"\b(fix(e[sd])?|bug|defect|hotfix|regression|patch)\b", meta.subject, re.I
                            )
                        ),
                    )
                )
                entry = authors.setdefault(
                    aid,
                    {
                        "name": meta.author_name,
                        "first": meta.committer_date,
                        "last": meta.committer_date,
                        "commits": 0,
                        "bot": is_bot,
                    },
                )
                entry["first"] = min(entry["first"], meta.committer_date)
                entry["last"] = max(entry["last"], meta.committer_date)
                entry["commits"] += 1
        commits.sort(key=lambda c: (c.committer_date, c.sha), reverse=True)
        self.commits = commits
        first = min(commits, key=lambda c: c.committer_date)
        self.put(
            Key.REPO_HEAD,
            RepoHead(
                sha=self.head_sha,
                committer_date=self.head_date,
                author_date=self.head_date,
                ref="main",
                default_branch="main",
                first_commit_sha=first.sha,
                first_commit_date=first.committer_date,
                commit_count=len(commits),
            ),
        )
        self.put(Key.HISTORY_COMMITS, CommitLog(head_sha=self.head_sha, commits=tuple(commits)))
        self.put(
            Key.HISTORY_AUTHORS,
            AuthorTable(
                authors=tuple(
                    AuthorInfo(
                        id=aid,
                        display_name=a["name"],
                        first_commit=a["first"],
                        last_commit=a["last"],
                        commits=a["commits"],
                        is_bot=a["bot"],
                    )
                    for aid, a in sorted(authors.items())
                )
            ),
        )
        if not self.system:
            facts = self.repos[0][1]
            ordered = sorted(facts.commits, key=lambda c: c.meta.committer_date)
            snaps: list[SnapshotRef] = []
            before = [c for c in ordered if c.meta.committer_date < CUTOFF]
            cutoff_sha = before[-1].meta.sha if before else None
            for c in ordered[:-1]:
                markers: tuple[str, ...] = ("cutoff", "baseline") if c.meta.sha == cutoff_sha else ("grid",)
                if c is ordered[0] or c.meta.sha == cutoff_sha:
                    snaps.append(
                        SnapshotRef(
                            sha=c.meta.sha,
                            date=c.meta.committer_date,
                            markers=markers,  # type: ignore[arg-type]
                            label="2025-03-01" if c.meta.sha == cutoff_sha else None,
                        )
                    )
            snaps.append(SnapshotRef(sha=self.head_sha, date=self.head_date, is_head=True, markers=("head",)))
            self.snapshots = snaps
            self.put(
                Key.REPO_SNAPSHOTS,
                SnapshotList(
                    snapshots=tuple(snaps), strategy="adaptive_first_parent", cutoff_date="2025-03-01"
                ),
            )
        else:
            self.snapshots = [
                SnapshotRef(sha=self.head_sha, date=self.head_date, is_head=True, markers=("head",))
            ]

        inventory = []
        for path, file in self.files.items():
            cls = self.file_class(path)
            role = None
            if cls is FileClass.SOURCE:
                role = (
                    SourceRole.TOOLING
                    if FILTER.tooling.matches(path)
                    else (SourceRole.EXAMPLE if FILTER.example.matches(path) else SourceRole.PRODUCTION)
                )
            inventory.append(
                InventoryFile(
                    path=path,
                    blob=file.blob,
                    size=file.size,
                    file_class=cls,
                    language=file.language,
                    tier=(Tier.PRECISE if file.language in ("java", "typescript") else Tier.UNIVERSAL)
                    if file.is_source
                    else None,
                    role=role,
                    reasons=("path:test",) if cls is FileClass.TEST else (),
                )
            )
        self.inventory = FileInventory(files=tuple(sorted(inventory, key=lambda f: f.path)))
        self.put(Key.INVENTORY_FILES, self.inventory)

        loc = {p: self.files[p].code_lines() for p in self.files if self.files[p].language}
        self.loc = {p: c[0] for p, c in loc.items()}
        total = sum(self.loc[p] for p in self.analyzed())
        languages = Counter(self.files[p].language for p in self.analyzed())
        shares = tuple(
            sorted(
                (
                    LanguageShare(
                        language=lang or "unknown",
                        files=n,
                        code_lines=sum(
                            self.loc[p] for p in self.analyzed() if self.files[p].language == lang
                        ),
                        share=round(
                            sum(self.loc[p] for p in self.analyzed() if self.files[p].language == lang)
                            / total,
                            6,
                        ),
                    )
                    for lang, n in languages.items()
                ),
                key=lambda s: s.language,
            )
        )
        manifests = tuple(
            sorted(p for p in self.files if posixpath.basename(p) in ("pom.xml", "package.json"))
        )
        self.put(
            Key.REPO_PROFILE,
            RepoProfile(
                repo_type="mixed" if self.system else "app",
                languages=shares,
                build_systems=tuple(sorted({"maven" if p.endswith("pom.xml") else "npm" for p in manifests})),
                declared_standards=tuple(
                    DeclaredStandard(tool="typescript", path=p, readable_without_execution=True)
                    for p in self.files
                    if p.endswith("tsconfig.json")
                ),
                test_frameworks=("junit5",) if any(self.files[p].is_test for p in self.analyzed()) else (),
                subsystems=tuple(
                    Subsystem(name=k, root=k, language="java" if "backend" in r.name else "typescript")
                    for k, r in self.repos
                )
                if self.system
                else (),
                manifests=manifests,
                frameworks=tuple(
                    sorted(
                        ({"spring"} if any(self.files[p].language == "java" for p in self.files) else set())
                        | ({"angular"} if any("@angular" in f.text for f in self.files.values()) else set())
                    )
                ),
            ),
        )

    # ------------------------------------------------------------------ stage 2
    def resolve_imports(self) -> list[ResolvedImport]:
        fqn: dict[str, str] = {}
        for path, file in self.files.items():
            if file.language == "java" and file.package:
                for t in file.types:
                    fqn[f"{file.package}.{t.name}"] = path
        packages = {self.files[p].package for p in fqn.values()}
        workspace = {}
        for path, file in self.files.items():
            if path.endswith("package.json") and '"name"' in file.text:
                name = re.search(r'"name":\s*"([^"]+)"', file.text)
                if name:
                    workspace[name.group(1)] = posixpath.dirname(path)
        result: list[ResolvedImport] = []
        for path in self.analyzed():
            file = self.files[path]
            prod = not file.is_test
            for imp in file.imports:
                span = self.span(path, imp.line)
                target = None
                method = None
                external = None
                ecosystem = None
                status = ResolutionStatus.EXTERNAL
                if file.language == "java":
                    target = fqn.get(imp.specifier)
                    method = "jvm_fqn" if target else None
                    if target is None:
                        pkg = imp.specifier.rsplit(".", 1)[0]
                        if pkg in packages:
                            status = ResolutionStatus.UNRESOLVED_LOCAL
                        else:
                            external = ".".join(imp.specifier.split(".")[:3])
                            ecosystem = "maven"
                elif file.language == "typescript":
                    base = posixpath.dirname(path)
                    spec = imp.specifier
                    candidates = []
                    if spec.startswith("."):
                        candidates.append(posixpath.normpath(posixpath.join(base, spec)))
                        method = "relative"
                    elif spec.startswith("@app/"):
                        root = (path.split("/", 1)[0] + "/") if self.system else ""
                        candidates.append(f"{root}src/app/{spec[5:]}")
                        method = "tsconfig_paths"
                    elif spec in workspace and any(
                        self.repo_of[path] == self.repo_of.get(f"{workspace[spec]}/index.ts", "?")
                        for _ in [0]
                    ):
                        candidates.append(f"{workspace[spec]}/index")
                        method = "workspace"
                    for candidate in candidates:
                        for ext in ("", ".ts", "/index.ts"):
                            if candidate + ext in self.files:
                                target = candidate + ext
                                break
                    if target is None and not candidates:
                        parts = spec.split("/")
                        external = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
                        ecosystem = "npm"
                    elif target is None:
                        status = ResolutionStatus.UNRESOLVED_LOCAL
                if target is not None:
                    status = ResolutionStatus.RESOLVED
                result.append(
                    ResolvedImport(
                        source=path,
                        target=target,
                        target_kind="file" if target else None,
                        external=external,
                        ecosystem=ecosystem,
                        span=span,
                        kind="import",
                        type_only=imp.type_only,
                        status=status,
                        method=method if target else None,
                        language=file.language,
                    )
                )
                _ = prod
        # same-package references (Java): class names of the own package used without import
        for path in self.analyzed():
            file = self.files[path]
            if file.language != "java" or not file.package:
                continue
            for other_fqn, other_path in sorted(fqn.items()):
                if other_path == path or other_fqn.rsplit(".", 1)[0] != file.package:
                    continue
                simple = other_fqn.rsplit(".", 1)[1]
                for number, line in enumerate(file.lines, start=1):
                    if re.search(rf"\b{simple}\b", line) and not line.strip().startswith(
                        ("import", "package")
                    ):
                        result.append(
                            ResolvedImport(
                                source=path,
                                target=other_path,
                                target_kind="file",
                                span=self.span(path, number),
                                kind="same_package",
                                status=ResolutionStatus.RESOLVED,
                                method="jvm_same_package",
                                language="java",
                            )
                        )
                        break
        result.sort(key=lambda r: (r.source, r.span.start_line, r.target or "", r.external or ""))
        return result

    def stage2(self) -> None:
        self.put(
            Key.METRICS_LOC,
            LocTable(
                files=tuple(
                    LocEntry(path=p, language=self.files[p].language or "unknown", code=c, comment=m, blank=b)
                    for p in sorted(self.files)
                    if self.files[p].language
                    for c, m, b in [self.files[p].code_lines()]
                ),
                tool_version="fixture",
            ),
        )
        functions: list[FunctionComplexity] = []
        universal: list[UniversalFile] = []
        hasher = similarity.MinHasher(num_perm=16, seed=42)
        syntax: list[SyntaxFile] = []
        for path in self.analyzed():
            file = self.files[path]
            lines = file.lines
            ufuncs = []
            for t in file.types:
                for m in t.methods:
                    body = lines[m.start - 1 : m.end]
                    functions.append(
                        FunctionComplexity(
                            path=path,
                            name=m.name,
                            long_name=f"{t.name}::{m.name}",
                            span=LineSpan(start_line=m.start, end_line=m.end),
                            ccn=_ccn(body),
                            nloc=len([b for b in body if b.strip()]),
                            tokens=len(similarity.tokenize("\n".join(body))),
                            parameters=len(m.params),
                            max_nesting=_nesting(body),
                        )
                    )
                    ufuncs.append(
                        UniversalFunction(
                            name=m.name,
                            span=LineSpan(start_line=m.start, end_line=m.end),
                            minhash=hasher.signature(
                                similarity.shingles(similarity.tokenize("\n".join(body)))
                            ),
                        )
                    )
            indents = [(len(line) - len(line.lstrip(" "))) // 4 for line in lines if line.strip()]
            universal.append(
                UniversalFile(
                    path=path,
                    language=file.language or "unknown",
                    indent_complexity_sum=sum(indents),
                    indent_complexity_max=max(indents, default=0),
                    nesting_max=max(indents, default=0),
                    style=StyleFingerprint(
                        indent="spaces",
                        indent_width=4 if file.language == "java" else 2,
                        line_endings="lf",
                        long_line_share=round(
                            sum(1 for line in lines if len(line) > 120) / max(1, len(lines)), 6
                        ),
                        trailing_whitespace_share=0.0,
                        quotes="double" if file.language == "java" else "single",
                        semicolons="always",
                        brace_style="same_line",
                        naming_violation_share=0.0,
                    ),
                    functions=tuple(ufuncs),
                )
            )
            syntax.append(self.syntax_file(path))
        self.put(
            Key.COMPLEXITY_FUNCTIONS,
            FunctionComplexityTable(functions=tuple(functions), tool_version="fixture"),
        )
        self.put(
            Key.UNIVERSAL_FILES,
            UniversalIndex(files=tuple(universal), minhash_permutations=16, shingle_size=5),
        )
        self.syntax = SyntaxIndex(files=tuple(sorted(syntax, key=lambda s: s.path)))
        self.functions = functions
        self.put(Key.SYNTAX_FILES, self.syntax)
        rows: dict[tuple[str, Tier], list[str]] = defaultdict(list)
        for s in self.syntax.files:
            rows[(s.language, s.tier)].append(s.path)
        self.put(
            Key.COVERAGE_PARSE,
            ParseCoverage(
                rows=tuple(
                    TierCoverage(
                        language=lang, tier=tier, files=len(ps), code_lines=sum(self.loc[p] for p in ps)
                    )
                    for (lang, tier), ps in sorted(rows.items(), key=lambda kv: (kv[0][0], kv[0][1].rank))
                )
            ),
        )

        self.imports = self.resolve_imports()
        self.put(
            Key.DEPS_INTERNAL,
            DependencyEdges(imports=tuple(i for i in self.imports if i.status is ResolutionStatus.RESOLVED)),
        )
        usage: dict[tuple[str, str], list[CodeSpan]] = defaultdict(list)
        for i in self.imports:
            if i.status is ResolutionStatus.EXTERNAL and i.external:
                usage[(i.ecosystem or "unknown", i.external)].append(i.span)
        self.put(
            Key.DEPS_EXTERNAL_USAGE,
            ExternalUsage(
                packages=tuple(
                    ExternalPackageUsage(
                        ecosystem=e, name=n, importers=tuple(sorted(s, key=lambda x: x.sort_key))
                    )
                    for (e, n), s in sorted(usage.items())
                )
            ),
        )
        cov: dict[tuple[str, str], Counter[ResolutionStatus]] = defaultdict(Counter)
        methods: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
        for i in self.imports:
            root = i.source.split("/", 1)[0]
            cov[(i.language or "unknown", root)][i.status] += 1
            if i.method:
                methods[(i.language or "unknown", root)][i.method] += 1
        totals: Counter[ResolutionStatus] = Counter()
        for c in cov.values():
            totals.update(c)
        self.put(
            Key.COVERAGE_IMPORTS,
            ImportCoverage(
                rows=tuple(
                    ImportCoverageRow(
                        language=lang,
                        root=root,
                        status_counts=dict(sorted(c.items())),
                        method_counts=dict(sorted(methods[(lang, root)].items())),
                        type_only=sum(
                            1 for i in self.imports if i.type_only and i.source.split("/", 1)[0] == root
                        ),
                    )
                    for (lang, root), c in sorted(cov.items())
                ),
                resolution_rate=resolution_rate(dict(totals)),
            ),
        )

        packages: list[Package] = []
        manifests: list[Manifest] = []
        for path, file in self.files.items():
            name = posixpath.basename(path)
            declared = []
            if name == "pom.xml":
                for match in re.finditer(
                    r"<artifactId>([^<]+)</artifactId>\s*<version>([^<]+)</version>", file.text
                ):
                    line = file.text[: match.start()].count("\n") + 1
                    group = re.findall(r"<groupId>([^<]+)</groupId>", file.text[: match.start()])[-1]
                    if match.group(1) not in ("shop", "petshop-backend"):
                        declared.append(
                            DeclaredDependency(
                                name=f"{group}:{match.group(1)}", version_spec=match.group(2), line=line
                            )
                        )
                group = re.search(r"<groupId>([^<]+)</groupId>", file.text)
                artifact = re.search(r"<artifactId>([^<]+)</artifactId>", file.text)
                manifests.append(
                    Manifest(
                        path=path,
                        ecosystem="maven",
                        published_name=f"{group.group(1)}:{artifact.group(1)}"
                        if group and artifact
                        else None,
                        declared=tuple(declared),
                    )
                )
            elif name == "package.json":
                for number, line in enumerate(file.lines, start=1):
                    dep = re.match(r'\s*"(@?[\w./-]+)":\s*"([\d.^~]+)"', line)
                    if dep and number > 3:
                        declared.append(
                            DeclaredDependency(name=dep.group(1), version_spec=dep.group(2), line=number)
                        )
                published = re.search(r'"name":\s*"([^"]+)"', file.text)
                manifests.append(
                    Manifest(
                        path=path,
                        ecosystem="npm",
                        published_name=published.group(1) if published else None,
                        declared=tuple(declared),
                    )
                )
            for d in declared:
                packages.append(
                    Package(
                        ecosystem="maven" if name == "pom.xml" else "npm",
                        name=d.name,
                        version=d.version_spec,
                        direct=True,
                        manifest_path=path,
                        manifest_line=d.line,
                    )
                )
        self.manifests = manifests
        self.put(
            Key.DEPS_INVENTORY,
            DependencyInventory(
                packages=tuple(sorted(packages, key=lambda p: (p.ecosystem, p.name))), tool_version="fixture"
            ),
        )
        self.put(Key.DEPS_MANIFESTS, ManifestIndex(manifests=tuple(sorted(manifests, key=lambda m: m.path))))
        tests = []
        for path in self.analyzed():
            if self.files[path].is_test:
                refs = tuple(
                    sorted(
                        {i.target for i in self.imports if i.source == path and i.target}
                        | {
                            p
                            for p in self.analyzed()
                            if posixpath.basename(p).replace(".java", "Test.java") == posixpath.basename(path)
                        }
                    )
                )
                tests.append(TestFile(path=path, framework="junit5", kind="unit", referenced_files=refs))
        self.tests = tests
        self.put(Key.TESTS_INVENTORY, TestInventory(files=tuple(tests)))
        spec_files, spec_endpoints = [], []
        for path, file in self.files.items():
            if posixpath.basename(path).startswith("openapi"):
                spec_files.append(
                    SpecFile(
                        path=path,
                        title="Petshop API",
                        version="2.0.0",
                        server_prefix="",
                        external_refs_skipped=file.text.count('$ref: "http'),
                    )
                )
                for match in re.finditer(r"^  (/[^:]+):\n    (get|post|put|delete):", file.text, re.M):
                    line = file.text[: match.start()].count("\n") + 2
                    spec_endpoints.append(
                        SpecEndpoint(
                            method=match.group(2).upper(),
                            route=normalize_route(match.group(1)),  # type: ignore[arg-type]
                            operation_id="visitsOfOwner",
                            spec_span=self.span(path, line),
                            implemented_by=None,
                        )
                    )
        self.put(Key.CONTRACTS_SPECS, SpecEndpoints(files=tuple(spec_files), endpoints=tuple(spec_endpoints)))
        services, urls = [], []
        for path, file in self.files.items():
            if posixpath.basename(path) == "docker-compose.yml":
                for match in re.finditer(r"^  (\w+):\n    image: ([^\n]+)", file.text, re.M):
                    line = file.text[: match.start()].count("\n") + 1
                    services.append(
                        InfraService(
                            name=match.group(1),
                            kind="compose",
                            source=self.span(path, line),
                            image=match.group(2).strip(),
                        )
                    )
                for match in re.finditer(r"(API_URL): (http://([\w-]+):\d+/\S*)", file.text):
                    line = file.text[: match.start()].count("\n") + 1
                    urls.append(
                        ConfigUrl(
                            url=match.group(2),
                            host=match.group(3),
                            key=match.group(1),
                            source=self.span(path, line),
                        )
                    )
        self.put(Key.INFRA_SERVICES, InfraIndex(services=tuple(services), urls=tuple(urls)))

    def syntax_file(self, path: str) -> SyntaxFile:
        file = self.files[path]
        lang = file.language or "unknown"
        types, functions, fields, sigs = [], [], [], []
        qual = (file.package + ".") if file.package else (posixpath.splitext(path)[0].replace("/", ".") + ".")
        for t in file.types:
            kind = {
                "class": TypeKind.CLASS,
                "interface": TypeKind.INTERFACE,
                "record": TypeKind.RECORD,
                "enum": TypeKind.ENUM,
            }[t.kind]
            types.append(
                TypeDecl(
                    name=t.name,
                    qualified_name=qual + t.name,
                    kind=kind,
                    span=LineSpan(start_line=t.start, end_line=t.end),
                    annotations=t.annotations,
                    interfaces=t.implements,
                )
            )
            for name, line, type_name in t.fields:
                fields.append(
                    FieldDecl(
                        name=name,
                        owner_type=qual + t.name,
                        type_name=type_name,
                        span=LineSpan(start_line=line, end_line=line),
                    )
                )
            endpoint_handlers = {e[3] for e in file.endpoints}
            for m in t.methods:
                functions.append(
                    FunctionDecl(
                        name=m.name,
                        owner_type=qual + t.name,
                        signature=m.signature,
                        parameter_types=m.params,
                        return_type=m.return_type,
                        span=LineSpan(start_line=m.start, end_line=m.end),
                        cognitive=max(0, _ccn(file.lines[m.start - 1 : m.end]) - 1),
                        nesting_depth=_nesting(file.lines[m.start - 1 : m.end]),
                        field_accesses=m.fields_used,
                        intra_calls=tuple(c for c in m.calls if c in {x.name for x in t.methods}),
                        annotations=m.annotations,
                        is_constructor=m.is_constructor,
                        is_accessor=m.name.startswith("get") and len(m.fields_used) == 1,
                        is_public=m.is_public,
                    )
                )
                if m.is_public and not m.is_constructor:
                    sigs.append(
                        SignatureRef(
                            owner_type=qual + t.name,
                            name=m.name,
                            parameter_types=m.params,
                            return_type=m.return_type,
                            span=LineSpan(start_line=m.start, end_line=m.end),
                            is_endpoint=m.name in endpoint_handlers,
                        )
                    )
        refs = sorted({w for w in re.findall(r"\b([A-Z][A-Za-z0-9]+)\b", file.text)})
        caps = {
            Capability.TYPES,
            Capability.FUNCTIONS,
            Capability.FIELDS,
            Capability.FIELD_ACCESS,
            Capability.IMPORTS,
            Capability.TYPE_REFS,
            Capability.ANNOTATIONS,
            Capability.ENDPOINTS,
            Capability.HTTP_CALLS,
            Capability.MESSAGES,
            Capability.SIGNATURES,
            Capability.COGNITIVE,
            Capability.IDENTIFIERS,
        }
        return SyntaxFile(
            path=path,
            blob=file.blob,
            language=lang,
            tier=Tier.PRECISE,
            plugin_id=lang,
            plugin_version="fixture",
            capabilities=frozenset(caps),
            package=file.package,
            types=tuple(types),
            functions=tuple(functions),
            fields=tuple(fields),
            imports=tuple(
                ImportRef(
                    raw=i.raw,
                    specifier=i.specifier,
                    span=LineSpan(start_line=i.line, end_line=i.line),
                    type_only=i.type_only,
                )
                for i in file.imports
            ),
            type_refs=tuple(refs),
            identifiers={
                IdentKind.CLASS: tuple(sorted(t.name for t in file.types)),
                IdentKind.METHOD: tuple(sorted({m.name for t in file.types for m in t.methods})),
            },
            endpoints=tuple(
                Endpoint(
                    method=e[0],
                    route=normalize_route(e[1]),
                    raw_route=e[1],
                    handler=e[3],  # type: ignore[arg-type]
                    span=LineSpan(start_line=e[2], end_line=e[2]),
                    framework="spring",
                )
                for e in file.endpoints
            ),
            http_calls=tuple(
                HttpCall(
                    method=h.method,
                    route=normalize_route(h.raw),
                    raw=h.raw,  # type: ignore[arg-type]
                    span=LineSpan(start_line=h.line, end_line=h.line),
                    client_lib="angular_httpclient",
                )
                for h in file.http_calls
            ),
            messages=tuple(
                MessageRef(
                    direction=d,
                    topic=t,
                    raw=t,
                    span=LineSpan(start_line=n, end_line=n),  # type: ignore[arg-type]
                    technology="kafka",
                )
                for d, t, n in file.messages
            ),
            signatures=tuple(sigs),
            raw_facts={
                "rxjs_unmanaged_subscriptions": tuple(
                    str(n) for n, line in enumerate(file.lines, start=1) if ".subscribe()" in line
                )
            }
            if lang == "typescript"
            else {},
            is_test=file.is_test,
        )

    # ------------------------------------------------------------------ stage 3
    def layer_of(self, path: str) -> Layer | None:
        name = posixpath.basename(path)
        file = self.files[path]
        if any("Entity" in t.annotations for t in file.types):
            return Layer.DOMAIN
        for suffix, layer in (
            ("Controller", Layer.PRESENTATION),
            ("component", Layer.PRESENTATION),
            ("Service", Layer.APPLICATION),
            ("service", Layer.APPLICATION),
            ("Repository", Layer.PERSISTENCE),
            ("Listener", Layer.PRESENTATION),
        ):
            stem = posixpath.splitext(name)[0]
            if stem.endswith(suffix) or stem.endswith(f".{suffix}") or stem.endswith(f"{suffix}Impl"):
                return layer
        return None

    def stage3(self) -> None:
        entities: dict[str, Entity] = {}
        edges: dict[str, Edge] = {}

        def add(entity: Entity) -> None:
            entities.setdefault(entity.id, entity)

        roots = [self.repo_entity(k) for k, _ in self.repos] if self.system else ["repo:"]
        for (key, facts), root in zip(self.repos, roots, strict=True):
            add(Entity(id=root, kind=EntityKind.REPO, name=key or facts.name))
        modules: dict[str, list[str]] = defaultdict(list)
        for path in self.analyzed():
            mid = self.module_of(path)
            if mid:
                modules[mid].append(path)
        for mid, paths in modules.items():
            root = self.repo_entity(self.repo_of[paths[0]]) if self.system else "repo:"
            add(
                Entity(
                    id=mid,
                    kind=EntityKind.MODULE,
                    name=mid.rsplit(":", 1)[1],
                    parent_id=root,
                    attributes={"code_lines": sum(self.loc[p] for p in paths), "files": len(paths)},
                )
            )
            for path in paths:
                directory = posixpath.dirname(path)
                add(
                    Entity(
                        id=dir_id(directory),
                        kind=EntityKind.DIR,
                        name=posixpath.basename(directory),
                        parent_id=mid,
                    )
                )
                file = self.files[path]
                add(
                    Entity(
                        id=file_id(path),
                        kind=EntityKind.FILE,
                        name=posixpath.basename(path),
                        parent_id=dir_id(directory),
                        language=file.language,
                        layer=self.layer_of(path),
                        span=self.span(path, 1, max(1, len(file.lines) - 1)),
                        attributes={"code_lines": self.loc[path], "test": file.is_test},
                    )
                )
                for t in file.types:
                    qn = f"{file.package}.{t.name}" if file.package else t.name
                    add(
                        Entity(
                            id=symbol_id(file.language or "x", qn),
                            kind=EntityKind.INTERFACE if t.kind == "interface" else EntityKind.CLASS,
                            name=t.name,
                            qualified_name=qn,
                            parent_id=file_id(path),
                            language=file.language,
                            span=self.span(path, t.start, t.end),
                            layer=self.layer_of(path),
                        )
                    )
                for method, route, line, handler in file.endpoints:
                    eid = endpoint_id("ANY" if method == "ANY" else method, normalize_route(route))
                    add(
                        Entity(
                            id=eid,
                            kind=EntityKind.ENDPOINT,
                            name=f"{method} {normalize_route(route)}",
                            parent_id=file_id(path),
                            span=self.span(path, line),
                            attributes={"handler": handler},
                        )
                    )
        for entity in list(entities.values()):
            if entity.parent_id:
                e = Edge.make(EdgeKind.CONTAINS, entity.parent_id, entity.id, 1.0)
                edges[e.id] = e
        file_edges: dict[tuple[str, str, str], list[ResolvedImport]] = defaultdict(list)
        for imp in self.imports:
            if (
                imp.status is ResolutionStatus.RESOLVED
                and imp.target
                and file_id(imp.target) in entities
                and file_id(imp.source) in entities
            ):
                kind = EdgeKind.REFERENCES if imp.kind == "same_package" else EdgeKind.IMPORTS
                file_edges[(kind.value, imp.source, imp.target)].append(imp)
        module_edges: dict[tuple[str, str], list[ResolvedImport]] = defaultdict(list)
        self.file_edge_list: list[tuple[str, str, float, float]] = []
        for (kind, src, dst), imps in sorted(file_edges.items()):
            prod = (
                0.0
                if (self.files[src].is_test or self.files[dst].is_test)
                else float(sum(1 for i in imps if not i.type_only))
            )
            e = Edge.make(
                EdgeKind(kind),
                file_id(src),
                file_id(dst),
                float(len(imps)),
                evidence=tuple(i.span for i in imps[:20]),
                product_weight=prod,
            )
            edges[e.id] = e
            self.file_edge_list.append((src, dst, float(len(imps)), prod))
            ms, md = self.module_of(src), self.module_of(dst)
            if ms and md and ms != md:
                module_edges[(ms, md)].extend(imps)
        self.module_edges: dict[tuple[str, str], Edge] = {}
        for (ms, md), imps in sorted(module_edges.items()):
            prod = float(sum(1 for i in imps if not i.type_only and not self.files[i.source].is_test))
            ordered = sorted(
                imps,
                key=lambda i: (i.type_only, self.files[i.source].is_test, i.span.path, i.span.start_line),
            )
            e = Edge.make(
                EdgeKind.IMPORTS,
                ms,
                md,
                float(len(imps)),
                evidence=tuple(i.span for i in ordered[:20]),
                product_weight=prod,
            )
            edges[e.id] = e
            self.module_edges[(ms, md)] = e
        self.graph = CodeGraph(
            entities=tuple(entities[k] for k in sorted(entities)),
            edges=tuple(edges[k] for k in sorted(edges)),
        )
        self.put(Key.MODEL_GRAPH, self.graph)
        self.modules = modules
        assignment = {file_id(p): mid for mid, ps in modules.items() for p in ps}
        undirected = [(file_id(s), file_id(d), w) for s, d, w, _p in self.file_edge_list]
        nodes = sorted(assignment)
        clusters = community.louvain(nodes, undirected, seed=42)
        q = community.modularity(nodes, undirected, assignment)
        labels_a = [assignment[n] for n in nodes]
        labels_b = [clusters[n] for n in nodes]
        self.partition = ModulePartition(
            modules=tuple(
                ModuleInfo(
                    id=mid,
                    name=mid.rsplit(":", 1)[1],
                    language=self.files[ps[0]].language,
                    subsystem=self.repo_of[ps[0]] or None,
                    root_paths=tuple(sorted({posixpath.dirname(p) for p in ps})),
                    file_count=len(ps),
                    code_lines=sum(self.loc[p] for p in ps),
                    feature_group="owners" if mid.endswith(":owner") or mid.endswith(":owners") else None,
                )
                for mid, ps in sorted(modules.items())
            ),
            assignment=dict(sorted(assignment.items())),
            modularity_q=q,
            ami=community.ami(labels_a, labels_b),
            nmi=community.nmi(labels_a, labels_b),
            clusters=dict(sorted(clusters.items())),
            misplaced=(
                MisplacedCandidate(
                    file_id=file_id(next(p for p in self.analyzed() if p.endswith("ReportService.java"))),
                    current_module=module_id("reporting"),
                    suggested_module=module_id("inventory"),
                    edge_share=1.0,
                    confidence=0.5,
                ),
            )
            if self.name == "layered-java"
            else (),
            partition_reason="package segment after the base package (fixture)",
            depth=4,
        )
        self.put(Key.MODEL_MODULES, self.partition)
        self.put(
            Key.metrics("model.modules"),
            self.metric_table(
                "model.modules",
                [
                    *[("module_file_count", mid, float(len(ps))) for mid, ps in modules.items()],
                    ("modularity_q", self.root_id, q),
                ],
            ),
        )

        file_layers = {file_id(p): layer for p in self.analyzed() if (layer := self.layer_of(p)) is not None}
        self.file_layers = file_layers
        order = (Layer.PRESENTATION, Layer.APPLICATION, Layer.PERSISTENCE, Layer.DOMAIN)
        self.violations = [
            (s, d, i)
            for (k, s, d), imps in file_edges.items()
            for i in imps
            if (ls := file_layers.get(file_id(s)))
            and (ld := file_layers.get(file_id(d)))
            and order.index(ls) > order.index(ld)
        ]
        allowed = sum(
            len(i)
            for (_k, s, d), i in file_edges.items()
            if file_id(s) in file_layers and file_id(d) in file_layers
        )
        conformance = 1 - len(self.violations) / allowed if allowed else 1.0
        self.conformance = conformance
        apis = ()
        if self.name == "layered-java":
            apis = (
                ModuleApi(
                    module_id=module_id("inventory"),
                    api_paths=("src/main/java/de/example/shop/inventory/api",),
                    api_share=0.8,
                ),
            )
        self.put(
            Key.MODEL_ARCHITECTURE,
            ArchitectureModel(
                style="layered",
                confidence=round(conformance * 0.9, 6),
                alternatives=(
                    StyleCandidate(
                        style="layered",
                        fit=round(conformance * 0.9, 6),
                        conformance=conformance,
                        coverage=0.81,
                    ),
                    StyleCandidate(style="hexagonal", fit=0.31, conformance=0.55, coverage=0.32),
                ),
                roles=tuple(ModuleRole(module_id=mid, role="feature") for mid in sorted(modules)),
                file_layers=dict(sorted(file_layers.items())),
                layer_order=order,
                rules=tuple(
                    LayerRule(
                        source=a.value,
                        target=b.value,
                        allowed=order.index(a) < order.index(b),
                        origin="template",
                    )
                    for a in order
                    for b in order
                    if a != b
                ),
                rule_source="template",
                module_apis=apis,
            ),
        )

        self.stage3_contracts()
        self.stage3_history()

    @property
    def root_id(self) -> str:
        return "repo:" if not self.system else "repo:" + self.repos[0][0]

    def metric_table(self, step_id: str, rows: Iterable[tuple[str, str, float | None]]) -> MetricTable:
        unique = {(m, e): val for m, e, val in rows}
        return MetricTable(
            step_id=step_id,
            rows=tuple(
                MetricRow(metric_id=m, entity_id=e, value=val) for (m, e), val in sorted(unique.items())
            ),
        )

    def stage3_contracts(self) -> None:
        endpoints, calls, topics = [], [], defaultdict(lambda: {"p": [], "c": []})
        for s in self.syntax.files:
            for e in s.endpoints:
                endpoints.append(
                    ContractEndpoint(
                        id=endpoint_id(e.method, e.route),
                        method=e.method,
                        route=e.route,
                        span=self.span(s.path, e.span.start_line),
                        handler=e.handler,
                        framework=e.framework,
                    )
                )
            for h in s.http_calls:
                cid = re.sub(r"[^0-9a-f]", "", canonical_json({"p": s.path, "l": h.span.start_line}).hex())[
                    :12
                ]
                calls.append(
                    ContractCall(
                        id=cid,
                        method=h.method,
                        route=h.route,
                        span=self.span(s.path, h.span.start_line),
                        client_lib=h.client_lib,
                    )
                )
            for m in s.messages:
                topics[m.topic]["p" if m.direction == "produce" else "c"].append(
                    self.span(s.path, m.span.start_line)
                )
        matches, broken = [], []
        for call in calls:
            found = None
            for endpoint in endpoints:
                if endpoint.method != call.method:
                    continue
                a, b = route_segments(call.route), route_segments(endpoint.route)
                if len(a) == len(b) and all(x == y or "{}" in (x, y) for x, y in zip(a, b, strict=True)):
                    found = endpoint
                    break
            if found:
                matches.append(
                    ContractMatch(
                        call_id=call.id,
                        endpoint_id=found.id,
                        via="exact" if call.route == found.route else "placeholder",
                        confidence=1.0,
                    )
                )
            else:
                broken.append(call.id)
        matched = {m.endpoint_id for m in matches}
        edges = []
        for m in matches:
            call = next(c for c in calls if c.id == m.call_id)
            endpoint = next(e for e in endpoints if e.id == m.endpoint_id)
            edges.append(
                Edge.make(
                    EdgeKind.HTTP,
                    file_id(call.span.path),
                    file_id(endpoint.span.path),
                    1.0,
                    evidence=(call.span,),
                )
            )
        merged_edges = {e.id: e for e in edges}
        self.contracts = ContractIndex(
            endpoints=tuple(sorted({e.id: e for e in endpoints}.values(), key=lambda e: e.id)),
            calls=tuple(sorted(calls, key=lambda c: c.id)),
            matches=tuple(sorted(matches, key=lambda m: m.call_id)),
            broken_calls=tuple(sorted(broken)),
            orphan_endpoints=tuple(sorted({e.id for e in endpoints} - matched)),
            topics=tuple(
                TopicInfo(
                    id=topic_id(t),
                    name=t,
                    technology="kafka",
                    producers=tuple(v["p"]),
                    consumers=tuple(v["c"]),
                )
                for t, v in sorted(topics.items())
            ),
            edges=tuple(merged_edges[k] for k in sorted(merged_edges)),
        )
        self.put(Key.CONTRACTS_INDEX, self.contracts)

    def stage3_history(self) -> None:
        revisions: Counter[str] = Counter()
        together: Counter[tuple[str, str]] = Counter()
        for c in self.commits:
            if c.is_bot or c.is_mass_change:
                continue
            paths = sorted({file_id(f.path) for f in c.files if f.path in self.files})
            revisions.update(paths)
            for i in range(len(paths)):
                for j in range(i + 1, len(paths)):
                    together[(paths[i], paths[j])] += 1
        self.revisions = revisions
        pairs = []
        for (a, b), shared in sorted(together.items()):
            if shared < 2:
                continue
            ra, rb = revisions[a], revisions[b]
            pairs.append(
                CoChangePair(
                    a=a,
                    b=b,
                    shared_revisions=shared,
                    degree=round(2 * shared / (ra + rb), 6),
                    support=round(shared / len(self.commits), 6),
                    confidence_ab=round(shared / ra, 6),
                    confidence_ba=round(shared / rb, 6),
                    coupling_min=round(shared / min(ra, rb), 6),
                )
            )
        self.cochange = CoChangeTable(
            window_days=730,
            min_shared_revisions=2,
            revisions=dict(sorted(revisions.items())),
            pairs=tuple(pairs),
        )
        self.put(Key.HISTORY_COCHANGE, self.cochange)
        per_file: dict[str, Counter[str]] = defaultdict(Counter)
        first_author: dict[str, str] = {}
        for c in sorted(self.commits, key=lambda c: c.committer_date):
            for f in c.files:
                fid = file_id(f.path)
                per_file[fid][c.author_id] += 1
                first_author.setdefault(fid, c.author_id)
        files = []
        for fid, counts in sorted(per_file.items()):
            total = sum(counts.values())
            doas = {
                a: ownership.degree_of_authorship(first_author[fid] == a, n, total - n)
                for a, n in counts.items()
            }
            top = max(doas.values())
            authors = ownership.doa_authors(doas)
            files.append(
                FileOwnership(
                    file_id=fid,
                    authors=tuple(
                        FileAuthorship(
                            author_id=a,
                            doa_absolute=round(d, 6),
                            doa_normalized=round(d / top, 6),
                            is_author=a in authors,
                            share=round(counts[a] / total, 6),
                        )
                        for a, d in sorted(doas.items())
                    ),
                )
            )
        last = {}
        for c in self.commits:
            last[c.author_id] = max(last.get(c.author_id, c.committer_date), c.committer_date)
        self.ownership = OwnershipTable(files=tuple(files), last_activity=dict(sorted(last.items())))
        self.put(Key.HISTORY_OWNERSHIP, self.ownership)

    # ------------------------------------------------------------------ stage 5: findings
    def findings(self) -> dict[str, list[Finding]]:
        out: dict[str, list[Finding]] = defaultdict(list)
        nodes = sorted(self.modules)
        module_list = [(s, d, e.weight) for (s, d), e in self.module_edges.items()]
        cycles = galg.cyclic_components(nodes, module_list)
        self.cycles = cycles
        src_cycles = source("analyze.cycles", "networkx")
        if cycles:
            fb = self.factory.for_step(_Step("analyze.cycles"))
            for members in cycles:
                cyc_edges = [e for (s, d), e in self.module_edges.items() if s in members and d in members]
                cut = galg.Edge
                from app.domain.algorithms.fas import minimum_feedback_arc_set

                cuts = minimum_feedback_arc_set(members, [(e.source, e.target, e.weight) for e in cyc_edges])
                cut_weight = sum(self.module_edges[c].weight for c in cuts)
                anchor = members[0]
                fb.add(
                    rule_id="ARCH-001",
                    entities=members,
                    edges=cyc_edges,
                    facts=(
                        Fact.make(
                            "cycle_member_count",
                            anchor,
                            len(members),
                            f"{len(members)} Module im Zyklus",
                            src_cycles,
                            unit="modules",
                        ),
                        Fact.make(
                            "cut_import_count",
                            anchor,
                            cut_weight,
                            f"{int(cut_weight)} Import(e) lösen den Zyklus",
                            src_cycles,
                            unit="imports",
                            spans=tuple(s for c in cuts for s in self.module_edges[c].evidence),
                        ),
                    ),
                    template_vars={"n": len(members)},
                    fix_actions=tuple(
                        MeasureAction.cut_edge(self.module_edges[c], label=f"{c[0]} → {c[1]}") for c in cuts
                    ),
                )
                del cut
            out["analyze.cycles"] = list(fb.build())
        if self.violations:
            fb = self.factory.for_step(_Step("analyze.architecture_conformance"))
            spans = tuple(sorted({i.span for _s, _d, i in self.violations}, key=lambda s: s.sort_key))
            src = source("analyze.architecture_conformance")
            entities = sorted(
                {file_id(s) for s, _d, _i in self.violations} | {file_id(d) for _s, d, _i in self.violations}
            )
            fb.add(
                rule_id="ARCH-003",
                entities=entities,
                occurrences=spans,
                facts=(
                    Fact.make(
                        "layer_violation_imports",
                        self.root_id,
                        len(self.violations),
                        f"{len(self.violations)} Importe gegen die Schichtrichtung",
                        src,
                        unit="imports",
                        spans=spans,
                    ),
                ),
                anchor=grouped_anchor("ARCH-003:presentation", self.root_id),
            )
            out["analyze.architecture_conformance"] = list(fb.build())
        if self.name == "layered-java":
            self.layered_java_findings(out)
        if self.name in ("fullstack-backend", "fullstack-system"):
            fb = self.factory.for_step(_Step("analyze.system" if self.system else "analyze.contracts"))
            if not self.system:
                lonely = [t for t in self.contracts.topics if t.producers and not t.consumers]
                for t in lonely:
                    fb.add(
                        rule_id="CON-003",
                        entities=(t.id,),
                        occurrences=t.producers,
                        facts=(
                            Fact.make(
                                "module_file_count",
                                t.id,
                                len(t.producers),
                                f"{len(t.producers)} Producer, kein Consumer",
                                source("analyze.contracts"),
                                spans=t.producers,
                            ),
                        ),
                        anchor=contract_anchor("TOPIC", t.name),
                    )
                out["analyze.contracts"] = list(fb.build())
        if self.system:
            self.system_findings(out)
        if self.name == "fullstack-frontend":
            fb = self.factory.for_step(_Step("analyze.curated_rules"))
            path = "src/app/owners/owner-list.component.ts"
            line = self.files[path].line_of(".subscribe()")
            fb.add(
                rule_id="PAT-001",
                entities=(file_id(path), self.module_of(path) or ""),
                dimension=Dimension.MODIFIABILITY,
                occurrences=(self.span(path, line),),
                facts=(
                    Fact.make(
                        "fan_out",
                        file_id(path),
                        1,
                        "1 subscribe() ohne unsubscribe/takeUntil",
                        source("analyze.curated_rules", "ast-grep"),
                        spans=(self.span(path, line),),
                    ),
                ),
                anchor=grouped_anchor("PAT-001:rxjs-unmanaged-subscribe", self.module_of(path) or ""),
                tags=("rxjs",),
            )
            out["analyze.curated_rules"] = list(fb.build())
        return out

    def layered_java_findings(self, out: dict[str, list[Finding]]) -> None:
        def p(name: str) -> str:
            return next(path for path in self.files if path.endswith(f"/{name}.java"))

        def cls(name: str) -> str:
            file = self.files[p(name)]
            return symbol_id("java", f"{file.package}.{name}")

        ps, cs, os_, oc, rs = (
            p("PaymentService"),
            p("CustomerService"),
            p("OrderService"),
            p("OrderController"),
            p("ReportService"),
        )
        pay = self.files[ps].types[0]
        fb = self.factory.for_step(_Step("analyze.god_class"))
        wmc = sum(_ccn(self.files[ps].lines[m.start - 1 : m.end]) for m in pay.methods)
        fb.add(
            rule_id="DES-001",
            entities=(cls("PaymentService"),),
            primary_span=self.span(ps, pay.start, pay.end),
            facts=(
                Fact.make(
                    "wmc",
                    cls("PaymentService"),
                    wmc,
                    f"WMC {wmc} (Summe der Methodenkomplexität)",
                    source("analyze.god_class"),
                    spans=(self.span(ps, pay.start, pay.end),),
                ),
            ),
        )
        out["analyze.god_class"] = list(fb.build())
        cust = self.files[cs].types[0]
        groups = (("addPoints", "points"), ("endpoint", "subscribe"))
        fb = self.factory.for_step(_Step("analyze.cohesion"))
        fb.add(
            rule_id="DES-002",
            entities=(cls("CustomerService"),),
            primary_span=self.span(cs, cust.start, cust.end),
            facts=(
                Fact.make(
                    "lcom4",
                    cls("CustomerService"),
                    2,
                    "LCOM4 = 2 (zwei unabhängige Methodengruppen)",
                    source("analyze.cohesion"),
                    spans=(self.span(cs, cust.start, cust.end),),
                ),
            ),
            fix_actions=(
                MeasureAction.split_class(cls("CustomerService"), groups, "Kunden-Punkte / Newsletter"),
            ),
        )
        out["analyze.cohesion"] = list(fb.build())
        osv = self.files[os_]
        concern_spans = tuple(
            self.span(os_, osv.line_of(x)) for x in ("EntityManager;", "RestTemplate;", "KafkaTemplate;")
        )
        fb = self.factory.for_step(_Step("analyze.concerns"))
        fb.add(
            rule_id="DES-003",
            entities=(cls("OrderService"),),
            occurrences=concern_spans,
            facts=(
                Fact.make(
                    "concern_count",
                    cls("OrderService"),
                    3,
                    "3 Bereiche: Persistenz, HTTP, Messaging",
                    source("analyze.concerns"),
                    spans=concern_spans,
                ),
            ),
        )
        out["analyze.concerns"] = list(fb.build())
        ocf = self.files[oc]
        leak_line = ocf.line_of("public Order getOrder")
        fb = self.factory.for_step(_Step("analyze.entity_leak"))
        fb.add(
            rule_id="ARCH-009",
            entities=(file_id(oc), cls("Order")),
            occurrences=(self.span(oc, leak_line),),
            facts=(
                Fact.make(
                    "fan_in",
                    file_id(oc),
                    1,
                    "1 Endpunkt gibt die Entity Order zurück",
                    source("analyze.entity_leak"),
                    spans=(self.span(oc, leak_line),),
                ),
            ),
        )
        out["analyze.entity_leak"] = list(fb.build())
        bypass_line = self.files[rs].line_of("import de.example.shop.inventory.internal.StockRepository")
        fb = self.factory.for_step(_Step("analyze.module_api"))
        fb.add(
            rule_id="ARCH-007",
            entities=(module_id("inventory"), module_id("reporting")),
            occurrences=(self.span(rs, bypass_line),),
            facts=(
                Fact.make(
                    "fan_in",
                    module_id("inventory"),
                    0.8,
                    "80 % der Zugriffe gehen über die API, 1 Datei umgeht sie",
                    source("analyze.module_api"),
                    spans=(self.span(rs, bypass_line),),
                ),
            ),
        )
        out["analyze.module_api"] = list(fb.build())
        fb = self.factory.for_step(_Step("analyze.curated_rules"))
        psf = self.files[ps]
        for rule_key, needle, dim, label in (
            ("field-injection", "@Autowired", Dimension.MODIFIABILITY, "Feldinjektion"),
            (
                "transactional-private",
                "@Transactional",
                Dimension.ANALYSABILITY,
                "@Transactional auf private Methode",
            ),
        ):
            line = psf.line_of(needle)
            fb.add(
                rule_id="PAT-001",
                entities=(module_id("payment"), file_id(ps)),
                dimension=dim,
                occurrences=(self.span(ps, line, line + 1),),
                facts=(
                    Fact.make(
                        "fan_out",
                        f"{file_id(ps)}#{rule_key}",
                        1,
                        f"1× {label}",
                        source("analyze.curated_rules", "ast-grep"),
                        spans=(self.span(ps, line, line + 1),),
                    ),
                ),
                anchor=code_anchor(cls("PaymentService"), normalize_code_line(psf.lines[line - 1]), 0),
                tags=(rule_key,),
            )
        out["analyze.curated_rules"] = list(fb.build())
        fb = self.factory.for_step(_Step("analyze.hotspots"))
        rev = self.revisions[file_id(ps)]
        fb.add(
            rule_id="EVO-001",
            entities=(file_id(ps),),
            primary_span=self.span(ps, 1, len(psf.lines) - 1),
            facts=(
                Fact.make("revisions_12m", file_id(ps), rev, f"{rev} Änderungen", source("analyze.hotspots")),
                Fact.make(
                    "hotspot_score",
                    file_id(ps),
                    1.0,
                    "Hotspot-Score 1,0 (Top 1)",
                    source("analyze.hotspots"),
                    context=FactContext(rank=1, total=len(self.analyzed())),
                    spans=(self.span(ps, 1, len(psf.lines) - 1),),
                ),
            ),
        )
        out["analyze.hotspots"] = list(fb.build())
        fb = self.factory.for_step(_Step("analyze.tests"))
        fb.add(
            rule_id="TST-001",
            entities=(module_id("payment"),),
            occurrences=tuple(self.span(x, 1) for x in sorted(self.modules[module_id("payment")])),
            facts=(
                Fact.make(
                    "module_file_count",
                    module_id("payment"),
                    len(self.modules[module_id("payment")]),
                    "3 Dateien, kein Test referenziert sie (statisch geschätzt)",
                    source("analyze.tests"),
                ),
            ),
            anchor=grouped_anchor("TST-001", module_id("payment")),
        )
        out["analyze.tests"] = list(fb.build())

    def system_findings(self, out: dict[str, list[Finding]]) -> None:
        fb = self.factory.for_step(_Step("analyze.system"))
        src = source("analyze.system")
        for call in self.contracts.calls:
            if call.id in self.contracts.broken_calls:
                fb.add(
                    rule_id="SYS-001",
                    entities=(file_id(call.span.path), "repo:frontend", "repo:backend"),
                    occurrences=(call.span,),
                    facts=(
                        Fact.make(
                            "fan_out",
                            f"{file_id(call.span.path)}#{call.route}",
                            1,
                            f"{call.method} {call.route} hat keinen Endpunkt im Backend",
                            src,
                            spans=(call.span,),
                        ),
                    ),
                    anchor=contract_anchor(call.method, call.route, call.span.path),
                )
        backend_manifest = next(m for m in self.manifests if m.path == "backend/shared-model/package.json")
        frontend_manifest = next(m for m in self.manifests if m.path == "frontend/package.json")
        dep = next(d for d in frontend_manifest.declared if d.name == "@petshop/shared-model")
        drift_spans = (self.span(frontend_manifest.path, dep.line), self.span(backend_manifest.path, 3))
        fb.add(
            rule_id="SYS-002",
            entities=("dep:npm:@petshop/shared-model", "repo:backend", "repo:frontend"),
            occurrences=drift_spans,
            facts=(
                Fact.make(
                    "fan_in",
                    "dep:npm:@petshop/shared-model",
                    2,
                    "veröffentlicht 2.0.0, genutzt 1.4.0",
                    src,
                    spans=drift_spans,
                ),
            ),
            anchor=grouped_anchor("SYS-002:@petshop/shared-model", "repo:"),
        )
        orphans = [e for e in self.contracts.endpoints if e.id in self.contracts.orphan_endpoints]
        if orphans:
            fb.add(
                rule_id="CON-002",
                entities=tuple(e.id for e in orphans),
                occurrences=tuple(e.span for e in orphans),
                facts=(
                    Fact.make(
                        "fan_in",
                        orphans[0].id,
                        0,
                        f"{len(orphans)} Endpunkt(e) ohne Aufrufer",
                        src,
                        spans=tuple(e.span for e in orphans),
                    ),
                ),
                anchor=grouped_anchor("CON-002", "repo:backend"),
            )
        out["analyze.system"] = list(fb.build())

    # ------------------------------------------------------------------ the rest
    def build(self) -> dict[str, BaseModel]:
        self.stage1()
        self.stage2()
        self.stage3()
        if self.system:
            self.out = {k: m for k, m in self.out.items()}
        per_step = self.findings()
        for spec in STEP_SPECS:
            if self.kind not in spec.analysis_kinds:
                continue
            for key in spec.provides:
                if key.startswith("findings/"):
                    self.put(
                        key,
                        FindingList(
                            findings=tuple(sorted(per_step.get(spec.id, []), key=lambda f: f.fingerprint))
                        ),
                    )
        self.metrics_tables()
        self.stage5()
        self.stage4()
        self.stage6_7()
        return self.out

    def metrics_tables(self) -> None:
        nodes = sorted(self.modules)
        module_list = [(s, d, e.weight) for (s, d), e in self.module_edges.items()]
        file_nodes = sorted(file_id(p) for p in self.analyzed())
        file_list = [(file_id(s), file_id(d), w) for s, d, w, _p in self.file_edge_list]
        self.pc_file = galg.propagation_cost(file_nodes, file_list)
        self.pc_module = galg.propagation_cost(nodes, module_list)
        fan = galg.fan_in_out(nodes, module_list)
        rows: dict[str, list[tuple[str, str, float | None]]] = {
            "analyze.cycles": [("module_cycle_count", self.root_id, float(len(self.cycles)))]
            + [("cycle_member_count", c[0], float(len(c))) for c in self.cycles],
            "analyze.coupling": [
                (m, n, v) for n, (fi, fo) in fan.items() for m, v in (("fan_in", fi), ("fan_out", fo))
            ],
            "analyze.propagation_cost": [("propagation_cost", self.root_id, self.pc_file)]
            + [("propagation_cost", n, None) for n in []],
            "analyze.architecture_conformance": [
                ("conformance", self.root_id, self.conformance),
                ("layer_violation_imports", self.root_id, float(len(self.violations))),
            ],
            "analyze.hotspots": [
                ("revisions_12m", fid, float(n))
                for fid, n in self.revisions.items()
                if fid.startswith("file:")
            ],
            "analyze.complexity_profile": [],
        }
        if self.name == "layered-java":
            rows["analyze.cohesion"] = [
                ("lcom4", symbol_id("java", "de.example.shop.customer.CustomerService"), 2.0)
            ]
        for spec in STEP_SPECS:
            if self.kind not in spec.analysis_kinds:
                continue
            for key in spec.provides:
                if key.startswith("metrics/") and key not in self.out:
                    step_id = key.split("/", 1)[1]
                    self.put(key, self.metric_table(step_id, rows.get(step_id, [])))

    def stage5(self) -> None:
        loc_total = sum(self.loc[p] for p in self.analyzed())
        cyc_lines = sum(self.loc[p] for c in self.cycles for m in c for p in self.modules[m])
        self.put(
            Key.STRUCTURE_SUMMARY,
            an.StructureSummary(
                propagation_cost_file=self.pc_file,
                propagation_cost_module=self.pc_module,
                propagation_cost_file_product=self.pc_file,
                module_cycle_count=len(self.cycles),
                module_cycle_count_product=len(self.cycles),
                largest_module_cycle=max((len(c) for c in self.cycles), default=0),
                file_cycle_count=0,
                largest_file_cycle=0,
                code_share_in_module_cycles=round(cyc_lines / loc_total, 6) if loc_total else None,
                modularity_q=self.partition.modularity_q,
                ami=self.partition.ami,
                cross_module_edge_share=round(len(self.module_edges) / max(1, len(self.file_edge_list)), 6),
                conformance=self.conformance,
                violation_count=len(self.violations),
                cycles=tuple(
                    an.CycleSummary(
                        members=c,
                        level="module",
                        is_runtime=True,
                        edge_count=sum(1 for (s, d) in self.module_edges if s in c and d in c),
                        code_share=round(cyc_lines / loc_total, 6),
                    )
                    for c in self.cycles
                ),
            ),
        )
        classes = []
        for s in self.syntax.files:
            for t in s.types:
                methods = [f for f in s.functions if f.owner_type == t.qualified_name]
                classes.append(
                    an.ClassDesign(
                        class_id=symbol_id(s.language, t.qualified_name),
                        file_path=s.path,
                        span=self.span(s.path, t.span.start_line, t.span.end_line),
                        wmc=sum(max(1, (f.cognitive or 0) + 1) for f in methods),
                        tcc=None,
                        lcom4=2 if t.name == "CustomerService" else 1,
                        lcom4_components=(("addPoints", "points"), ("endpoint", "subscribe"))
                        if t.name == "CustomerService"
                        else (),
                        is_god_class=t.name == "PaymentService",
                    )
                )
        self.put(
            Key.DESIGN_CLASSES, an.ClassDesignTable(classes=tuple(sorted(classes, key=lambda c: c.class_id)))
        )
        buckets = ((1, 10, "1-10"), (11, 20, "11-20"), (21, 50, "21-50"), (51, None, ">50"))
        total_nloc = sum(f.nloc for f in self.functions) or 1
        self.put(
            Key.COMPLEXITY_PROFILE,
            an.RiskProfiles(
                profiles=(
                    an.RiskProfile(
                        metric_id="ccn",
                        entity_id=self.root_id,
                        buckets=tuple(
                            an.RiskBucket(
                                label=label,
                                lower=lo,
                                upper=hi,
                                code_lines=(
                                    n := sum(
                                        f.nloc
                                        for f in self.functions
                                        if f.ccn >= lo and (hi is None or f.ccn <= hi)
                                    )
                                ),
                                share=round(n / total_nloc, 6),
                            )
                            for lo, hi, label in buckets
                        ),
                    ),
                )
            ),
        )
        self.put(
            Key.DUPLICATION_CLONES,
            an.CloneIndex(clones=(), duplicated_line_share=0.0, tool_version="fixture"),
        )
        self.put(
            Key.DUPLICATION_NEAR,
            an.NearDuplicateIndex(
                pairs=(), threshold=0.8, functions_considered=len(self.functions), rate_per_1000_functions=0.0
            ),
        )
        ranked = sorted(
            (
                (fid, n)
                for fid, n in self.revisions.items()
                if fid.startswith("file:") and fid[5:] in self.files and self.files[fid[5:]].is_source
            ),
            key=lambda x: (-x[1], x[0]),
        )
        rev_pct = dict(
            zip([r[0] for r in ranked], stats.percentile_ranks([float(r[1]) for r in ranked]), strict=True)
        )
        comp = {file_id(p): float(sum(f.ccn for f in self.functions if f.path == p)) for p in self.analyzed()}
        comp_pct = dict(zip(list(comp), stats.percentile_ranks(list(comp.values())), strict=True))
        hotspots = sorted(
            ((fid, round(rev_pct[fid] * comp_pct.get(fid, 0.0), 6)) for fid, _n in ranked),
            key=lambda x: (-x[1], x[0]),
        )
        self.put(
            Key.EVOLUTION_HOTSPOTS,
            an.HotspotTable(
                window_days=365,
                hotspots=tuple(
                    an.Hotspot(
                        file_id=fid,
                        revisions=self.revisions[fid],
                        complexity=comp.get(fid, 0.0),
                        complexity_metric="ccn_sum",
                        hotspot_score=s,
                        rank=i,
                        is_candidate=self.revisions[fid] >= 5,
                        has_tests=False,
                    )
                    for i, (fid, s) in enumerate(hotspots, start=1)
                ),
                pareto_code_share=0.2,
                pareto_change_share=0.5,
            ),
        )
        self.put(
            Key.EVOLUTION_CALIBRATION,
            an.Calibration(
                train_window=(self.head_date - timedelta(days=548), self.head_date - timedelta(days=183)),
                test_window=(self.head_date - timedelta(days=183), self.head_date),
                files_considered=len(ranked),
                bugfix_commits_in_test_window=0,
            ),
        )
        self.put(
            Key.EVOLUTION_SURVIVAL,
            an.SurvivalCurves(
                curves=(
                    an.SurvivalCurve(
                        cohort="before_2025-03-01",
                        points=(
                            an.SurvivalPoint(days=0, survival=1.0, at_risk=100),
                            an.SurvivalPoint(days=90, survival=0.97, at_risk=97),
                        ),
                    ),
                ),
                sample_files=len(self.analyzed()),
            ),
        )
        months: dict[str, int] = Counter(c.committer_date.strftime("%Y-%m") for c in self.commits)
        self.put(
            Key.EVOLUTION_PROCESS,
            an.ProcessMetrics(
                months=tuple(
                    an.MonthlyProcess(
                        month=m,
                        commits=n,
                        bugfix_share=round(
                            sum(
                                1
                                for c in self.commits
                                if c.is_bugfix and c.committer_date.strftime("%Y-%m") == m
                            )
                            / n,
                            6,
                        ),
                    )
                    for m, n in sorted(months.items())
                )
            ),
        )
        self.put(
            Key.KNOWLEDGE_SUMMARY,
            an.KnowledgeSummary(
                truck_factor=ownership.truck_factor(
                    {f.file_id: {a.author_id for a in f.authors if a.is_author} for f in self.ownership.files}
                ).value,
                knowledge_loss_share=0.0,
                congruence=None,
                modules=tuple(
                    an.ModuleKnowledge(
                        module_id=mid,
                        truck_factor=1,
                        authors=len(
                            {
                                a.author_id
                                for f in self.ownership.files
                                if f.file_id[5:] in ps
                                for a in f.authors
                            }
                        ),
                    )
                    for mid, ps in sorted(self.modules.items())
                ),
            ),
        )
        self.put(
            Key.QUALITY_STYLE,
            an.StyleProfile(
                languages=tuple(
                    an.LanguageStyle(
                        language=lang,
                        dominant={"indent": "spaces", "quotes": "double" if lang == "java" else "single"},
                        consistency=1.0,
                    )
                    for lang in sorted({self.files[p].language or "" for p in self.analyzed()})
                ),
                consistency=1.0,
                convention_entropy=0.0,
            ),
        )
        self.put(
            Key.QUALITY_LINT,
            an.LintSummary(
                mode="baseline", tools=(), tools_not_applicable={"ruff": "keine Python-Dateien"}, total=0
            ),
        )
        test_lines = sum(self.loc[p] for p in self.analyzed() if self.files[p].is_test)
        prod_lines = sum(self.loc[p] for p in self.analyzed() if not self.files[p].is_test)
        self.put(
            Key.TESTS_SUMMARY,
            TestSummary(
                test_lines=test_lines,
                production_lines=prod_lines,
                test_ratio=round(test_lines / prod_lines, 6) if prod_lines else None,
                test_file_share=round(len(self.tests) / len(self.analyzed()), 6),
                static_reference_share=round(
                    len({r for t in self.tests for r in t.referenced_files})
                    / max(1, len(self.analyzed()) - len(self.tests)),
                    6,
                ),
                modules=tuple(
                    ModuleTestStats(
                        module_id=mid,
                        test_lines=sum(self.loc[p] for p in ps if self.files[p].is_test),
                        production_lines=sum(self.loc[p] for p in ps if not self.files[p].is_test),
                    )
                    for mid, ps in sorted(self.modules.items())
                ),
            ),
        )
        self.put(
            Key.SECURITY_VULNS,
            an.VulnTable(vulnerabilities=(), coverage_notes=("OSV im Fixture nicht abgefragt",)),
        )
        flows = []
        if self.name == "layered-java":
            paths = {
                layer: [p for p in self.analyzed() if self.layer_of(p) and self.layer_of(p).value == layer]  # type: ignore[union-attr]
                for layer in ("domain", "persistence", "application", "presentation")
            }
            flows.append(
                an.DataFlow(
                    entity_id=symbol_id("java", "de.example.shop.order.Order"),
                    entity_name="Order",
                    reach=6,
                    layers=(
                        an.FlowLayerFiles(layer="entity", files=tuple(paths["domain"][:1]), total=1),
                        an.FlowLayerFiles(
                            layer="repository",
                            files=tuple(paths["persistence"]),
                            total=len(paths["persistence"]),
                        ),
                        an.FlowLayerFiles(
                            layer="service",
                            files=tuple(paths["application"]),
                            total=len(paths["application"]),
                        ),
                        an.FlowLayerFiles(
                            layer="resource",
                            files=tuple(paths["presentation"]),
                            total=len(paths["presentation"]),
                        ),
                    ),
                    endpoints=tuple(e.id for e in self.contracts.endpoints),
                    entity_leaks=(next(p for p in self.files if p.endswith("OrderController.java")),),
                )
            )
        self.put(Key.CONTRACTS_DATAFLOW, an.DataFlowSet(flows=tuple(flows)))
        self.scores = score(
            ScoringInput(
                metrics={f"rating:{d}": r for d, r in RATINGS[self.name].items()}, weights_profile="app"
            ),
            CONFIG.grading,
        )
        self.put(Key.SCORES, self.scores)

        all_findings = []
        for key in sorted(k for k in self.out if k.startswith("findings/")):
            all_findings.extend(self.out[key].findings)  # type: ignore[attr-defined]
        consolidated = []
        for f in sorted(all_findings, key=lambda f: f.fingerprint):
            spans = f.all_spans
            consolidated.append(
                f.model_copy(
                    update={
                        "production_weight": production_weight_for(spans, FILTER),
                        "links": FindingLinks(
                            primary=self.links.file_url(f.primary_span) if f.primary_span else None,
                            spans=tuple(SpanLink(span=s, url=self.links.file_url(s)) for s in spans[:50]),
                            commit=self.links.commit_url(spans[0].repo, spans[0].commit_sha)
                            if spans
                            else None,
                        ),
                    }
                )
            )
        self.findings_all = consolidated
        self.put(Key.FINDINGS_ALL, FindingList(findings=tuple(consolidated)))
        snippets = []
        for f in consolidated:
            for s in f.all_spans:
                text = self.files[s.path].lines
                start, end = max(1, s.start_line - 3), min(len(text), s.end_line + 3)
                if end - start + 1 > 80:
                    end = start + 79
                snippets.append(
                    Snippet(
                        repo=s.repo,
                        path=s.path,
                        start_line=start,
                        end_line=end,
                        commit_sha=s.commit_sha,
                        language=self.files[s.path].language,
                        content="\n".join(text[start - 1 : end]),
                    )
                )
        unique_snips = {(s.repo, s.path, s.start_line, s.end_line): s for s in snippets}
        self.put(
            Key.FINDINGS_SNIPPETS, SnippetSet(snippets=tuple(unique_snips[k] for k in sorted(unique_snips)))
        )

        overall = self.scores.overall
        ranked_input = []
        efforts = {"ARCH-001": Effort.M, "DES-001": Effort.L, "DES-002": Effort.M, "PAT-001": Effort.S}
        for f in consolidated:
            dim = self.scores.dimension(f.dimension)
            delta = {
                Severity.CRITICAL: 6.0,
                Severity.HIGH: 4.0,
                Severity.MEDIUM: 2.0,
                Severity.LOW: 1.0,
                Severity.INFO: 0.0,
            }[f.severity]
            to_dim = min(100.0, (dim.score or 50.0) + delta * 2)
            impact = (
                GradeImpact(
                    dimension=f.dimension,
                    from_grade=dim.grade or Grade.C,
                    to_grade=CONFIG.grading.grade_for(0.5 + to_dim / 20),
                    from_score=dim.score or 50.0,
                    to_score=to_dim,
                ),
                GradeImpact(
                    dimension="overall",
                    from_grade=overall.grade,
                    to_grade=CONFIG.grading.grade_for(0.5 + min(100.0, overall.score + delta) / 20),
                    from_score=overall.score,
                    to_score=min(100.0, overall.score + delta),
                ),
            )
            effort = efforts.get(f.rule_id, Effort.M)
            prio = finding_priority(
                PriorityInput(
                    severity=f.severity,
                    delta_overall_score_norm=delta / 100,
                    reach_percentile=0.8 if f.rule_id.startswith("ARCH") else 0.4,
                    churn_percentile=0.6,
                    confidence=f.confidence,
                    production_weight=f.production_weight,
                    effort=effort,
                )
            )
            ranked_input.append(
                f.model_copy(update={"impact": impact, "effort": effort, "priority": round(prio, 6)})
            )
        self.ranked = ranked_input
        self.put(Key.FINDINGS_RANKED_INPUT, FindingList(findings=tuple(ranked_input)))
        measures = []
        for f in sorted(ranked_input, key=lambda f: (-f.priority, f.fingerprint)):
            mtype = {
                "ARCH-001": MeasureType.BREAK_CYCLE,
                "DES-002": MeasureType.SPLIT_CLASS,
                "ARCH-003": MeasureType.FIX_VIOLATION,
                "ARCH-007": MeasureType.ROUTE_VIA_API,
                "SYS-002": MeasureType.UPGRADE_DEPENDENCY,
            }.get(f.rule_id)
            if mtype is None:
                continue
            measures.append(
                Measure(
                    id=f"m-{f.fingerprint}",
                    type=mtype,
                    title=f"Maßnahme: {f.title}",
                    finding_fingerprints=(f.fingerprint,),
                    actions=f.fix.actions if f.fix else (),
                    expected_impact=f.impact,
                    effort=f.effort or Effort.M,
                    rationale="Fixture-Maßnahme (wird von BE-22 berechnet).",
                    assumptions=("Die Funktion bleibt erhalten.",),
                    priority=f.priority,
                )
            )
        self.measures = measures
        self.put(Key.MEASURES_CANDIDATES, MeasureList(measures=tuple(measures)))

    def stage4(self) -> None:
        nodes = sorted(self.modules)
        cyc = {m for c in self.cycles for m in c}
        view_nodes = []
        for i, mid in enumerate(nodes):
            layer = Counter(self.file_layers.get(file_id(p)) for p in self.modules[mid]).most_common(1)[0][0]
            view_nodes.append(
                GraphNode(
                    id=mid,
                    label=mid.rsplit(":", 1)[1],
                    x=float(120 * (i % 4)),
                    y=float(100 * (i // 4)),
                    width=100.0,
                    height=40.0,
                    size=sum(self.loc[p] for p in self.modules[mid]),
                    layer=layer,
                    has_children=True,
                )
            )
        view_edges = [
            GraphViewEdge(
                id=e.id,
                source=s,
                target=d,
                weight=e.weight,
                product_weight=e.product_weight,
                css_class="cycle" if s in cyc and d in cyc else "normal",
            )
            for (s, d), e in sorted(self.module_edges.items())
        ]
        scope = self.root_id if not self.system else "repo:"
        self.graph_key = graph_view_key("module", scope)
        self.put(
            self.graph_key,
            GraphView(
                level="module",
                scope_id=scope,
                nodes=tuple(view_nodes),
                edges=tuple(view_edges),
                width=480.0,
                height=100.0 * (len(nodes) // 4 + 1),
            ),
        )
        index = {m: i for i, m in enumerate(nodes)}
        self.put(
            Key.VIEW_DSM_MODULE,
            DsmView(
                entities=tuple(nodes),
                labels=tuple(n.rsplit(":", 1)[1] for n in nodes),
                cells=tuple(
                    DsmCell(
                        row=index[s],
                        col=index[d],
                        weight=e.weight,
                        kind="cycle"
                        if s in cyc and d in cyc
                        else ("forward" if index[s] < index[d] else "backward"),
                    )
                    for (s, d), e in sorted(self.module_edges.items())
                ),
            ),
        )
        self.put(
            Key.VIEW_TREEMAP,
            TreemapView(
                root=TreemapNode(
                    id=scope,
                    name=self.name,
                    value=sum(self.loc[p] for p in self.analyzed()),
                    children=tuple(
                        TreemapNode(
                            id=mid,
                            name=mid.rsplit(":", 1)[1],
                            value=sum(self.loc[p] for p in ps),
                            children=tuple(
                                TreemapNode(id=file_id(p), name=posixpath.basename(p), value=self.loc[p])
                                for p in sorted(ps)
                            ),
                        )
                        for mid, ps in sorted(self.modules.items())
                    ),
                ),
                color_metrics=("hotspot_score", "revisions_12m"),
            ),
        )
        paths = sorted(self.analyzed())
        pidx = {p: i for i, p in enumerate(paths)}
        self.filegraph = CompactFileGraph(
            paths=tuple(paths),
            modules=tuple(nodes),
            module_of=tuple(index[self.module_of(p) or nodes[0]] for p in paths),
            edges=tuple((pidx[s], pidx[d], w) for s, d, w, _p in self.file_edge_list),
            product_edges=tuple((pidx[s], pidx[d], pw) for s, d, _w, pw in self.file_edge_list if pw > 0),
            cochange={
                pidx[pr.a[5:]]: (CoChangePartner(index=pidx[pr.b[5:]], probability=pr.confidence_ab),)
                for pr in self.cochange.pairs
                if pr.a[5:] in pidx and pr.b[5:] in pidx
            },
            tests=tuple(pidx[t.path] for t in self.tests),
            endpoints={
                pidx[e.span.path]: tuple(x.id for x in self.contracts.endpoints if x.span.path == e.span.path)
                for e in self.contracts.endpoints
                if e.span.path in pidx
            },
        )
        self.put(Key.VIEW_FILEGRAPH, self.filegraph)
        self.put(
            Key.VIEW_IMAGES,
            ImageSet(
                images=(
                    ImageRef(
                        id="module_graph",
                        artifact_key=Key.image("module_graph"),
                        width=2,
                        height=2,
                        alt="Modulgraph",
                    ),
                )
            ),
        )
        self.put(Key.image("module_graph"), BinaryArtifact(media_type="image/png", data=tiny_png()))
        cut = [
            (pidx[s], pidx[d], w)
            for s, d, w, _p in self.file_edge_list
            if self.module_of(s) in cyc
            and self.module_of(d) in cyc
            and self.module_of(s) != self.module_of(d)
        ]
        base = SimMetrics(
            propagation_cost=self.pc_file,
            largest_cycle_size=max((len(c) for c in self.cycles), default=0),
            cycle_count=len(self.cycles),
            files_in_cycles=0,
            modules_in_cycles=len(cyc),
        )
        self.put(
            Key.SIMULATOR_PAYLOAD,
            SimulatorPayload(
                candidates=tuple(
                    SimCandidate(
                        source_index=s,
                        target_index=d,
                        weight=w,
                        module_pair=(nodes[self.filegraph.module_of[s]], nodes[self.filegraph.module_of[d]]),
                        rank=i,
                    )
                    for i, (s, d, w) in enumerate(cut, start=1)
                ),
                baseline=base,
                scenarios=(
                    SimScenario(
                        k="all",
                        metrics=base.model_copy(
                            update={"cycle_count": 0, "largest_cycle_size": 0, "modules_in_cycles": 0}
                        ),
                    ),
                ),
                algorithm_version="fixture-1",
            ),
        )

    def stage6_7(self) -> None:
        items = [
            RankItem(
                key=f.fingerprint,
                priority=f.priority,
                rule_id=f.rule_id,
                module=next((e for e in f.entity_ids if e.startswith("module:")), f.entity_ids[0]),
                node=f.entity_ids[0],
            )
            for f in self.ranked
        ]
        top = diversify(
            items,
            CONFIG.ranking.top_n,
            CONFIG.ranking.max_same_rule_in_top,
            CONFIG.ranking.max_same_module_in_top,
        )
        bundles = bundle_by_node(items)[: CONFIG.ranking.fix_first_n]
        ranked_fps = RankedFingerprints(
            top=tuple(i.key for i in top),
            fix_first=tuple(
                RankedEntry(rank=i, fingerprint=b.primary, bundled=b.bundled, priority=round(b.priority, 6))
                for i, b in enumerate(bundles, start=1)
            ),
        )
        self.put(Key.REPORT_TOP_FINDINGS, ranked_fps)
        by_fp = {f.fingerprint: f for f in self.ranked}
        candidates = list(ranked_fps.top)
        self.put(Key.JUDGE_CANDIDATES, JudgeCandidates(fingerprints=tuple(candidates)))
        packets = []
        for fp in candidates:
            f = by_fp[fp]
            facts = tuple(
                EvidenceFact(ref=f"F{i}", fact_id=x.id, label=x.label, value=x.value)
                for i, x in enumerate(f.facts, start=1)
            )
            snips = tuple(
                EvidenceSnippet(
                    ref=f"S{i}",
                    path=s.path,
                    start_line=s.start_line,
                    end_line=s.end_line,
                    code="\n".join(
                        f"{n}: {self.files[s.path].lines[n - 1]}"
                        for n in range(s.start_line, min(s.end_line, s.start_line + 5) + 1)
                    ),
                )
                for i, s in enumerate(f.all_spans[:2], start=1)
            )
            packets.append(
                EvidencePacket(
                    fingerprint=fp,
                    rule_id=f.rule_id,
                    title=f.title,
                    facts=facts,
                    snippets=snips,
                    entities=f.entity_ids,
                )
            )
        self.put(Key.JUDGE_PACKETS, EvidencePacketSet(packets=tuple(packets)))
        self.put(
            Key.JUDGE_RAW,
            LlmRawSet(results=tuple(LlmRawResult(fingerprint=fp, response=None) for fp in candidates)),
        )
        judgements = {
            fp: Judgement(text=by_fp[fp].summary, confidence="medium", provenance=Provenance.TEMPLATE)
            for fp in candidates
        }
        self.put(Key.JUDGE_JUDGEMENTS, JudgementSet(judgements=judgements))
        previews = tuple(
            LlmPreview(
                fingerprint=p.fingerprint,
                purpose="finding_judgement",
                template_id="finding_judgement",
                template_version="3",
                model=None,
                request={"packet": p.model_dump(mode="json")},
                estimated_input_tokens=len(canonical_json(p)) // 4,
                estimated_output_tokens=350,
                estimated_cost_eur=0.0,
            )
            for p in packets
        )
        self.put(Key.JUDGE_PREVIEWS, LlmPreviewSet(previews=previews))
        self.put(
            Key.JUDGE_MODULE_LABELS,
            ModuleLabels(
                labels=tuple(
                    ModuleLabel(
                        module_id=m.id,
                        name=m.name,
                        description=f"Ordner {m.name}",
                        provenance=Provenance.TEMPLATE,
                    )
                    for m in self.partition.modules
                )
            ),
        )
        usage = LlmUsageSummary(enabled=False, provider="none", preview_estimated_cost_eur=0.0)
        overall = self.scores.overall
        plan_steps, cumulative = [], overall.score
        for i, m in enumerate(self.measures, start=1):
            gain = next((x.delta_score for x in m.expected_impact if x.dimension == "overall"), 0.0)
            new = min(100.0, cumulative + gain)
            plan_steps.append(
                PlanStep(
                    rank=i,
                    measure_id=m.id,
                    cumulative_impact=(
                        GradeImpact(
                            dimension="overall",
                            from_grade=overall.grade,
                            to_grade=CONFIG.grading.grade_for(0.5 + new / 20),
                            from_score=overall.score,
                            to_score=new,
                        ),
                    ),
                )
            )
            cumulative = new
        final_grade = CONFIG.grading.grade_for(0.5 + cumulative / 20)
        plan = MeasurePlan(
            measures=tuple(self.measures),
            steps=tuple(plan_steps),
            grade_path=(overall.grade.value, final_grade.value),
            statement=f"Mit Maßnahmen 1–{len(self.measures)}: {overall.grade.value} → {final_grade.value}"
            if self.measures
            else "",
            matrix=tuple(
                MatrixPoint(
                    measure_id=m.id,
                    impact=next((x.delta_score for x in m.expected_impact if x.dimension == "overall"), 0.0),
                    effort_points={"S": 1.0, "M": 3.0, "L": 8.0}[m.effort.value],
                    quadrant="quick_win" if m.effort is Effort.S else "big_project",
                )
                for m in self.measures
            ),
        )
        self.put(Key.REPORT_PLAN, plan)
        weakest = min(
            (d for d in self.scores.dimensions if d.rating is not None), key=lambda d: d.rating or 0
        )
        sentences = (
            RefSentence(
                text=f"Kritischste Dimension ist {weakest.dimension.value} mit Note {weakest.grade.value if weakest.grade else '–'}.",
                refs=(Ref(kind="dimension", id=weakest.dimension.value),),
            ),
            *(
                (
                    RefSentence(
                        text="Zuerst angehen: "
                        + "; ".join(by_fp[fp].title for fp in ranked_fps.top[:3])
                        + ".",
                        refs=tuple(Ref(kind="finding", id=fp) for fp in ranked_fps.top[:3]),
                    ),
                )
                if ranked_fps.top
                else ()
            ),
            RefSentence(
                text=f"Analysiert wurden {len(self.analyzed())} Dateien in {len(self.modules)} Modulen.",
                refs=(Ref(kind="view", id=Key.VIEW_METHODOLOGY),),
            ),
        )
        verdict = (
            f"Gesamtnote {overall.grade.value}: {len(self.ranked)} gruppierte Findings, "
            f"am schwächsten ist {weakest.dimension.value}."
        )
        narrative = Narrative(
            sections=tuple(
                NarrativeSection(
                    id=f"dimension.{d.dimension.value}",
                    title=d.dimension.value,
                    text=f"Note {d.grade.value if d.grade else '–'}.",
                    provenance=Provenance.TEMPLATE,
                    refs=(Ref(kind="dimension", id=d.dimension.value),),
                )
                for d in self.scores.dimensions
            )
        )
        summary = ManagementSummary(sentences=sentences)
        self.put(Key.REPORT_NARRATIVE, NarrativeBundle(narrative=narrative, management_summary=summary))
        view_keys = sorted(
            {k for k in expected_keys(self.kind) if k.startswith("view.")}
            | {self.graph_key, Key.image("module_graph")}
            | {Key.dimension_view(d.value) for d in Dimension}
        )
        gaps = ()
        report = Report(
            meta=ReportMeta(
                product_name=PRODUCT_NAME,
                kind=self.kind,  # type: ignore[arg-type]
                repos=tuple(
                    ReportRepo(
                        key=k,
                        url=f"https://github.com/reposcope-fixtures/{r.name}",
                        host="github.com",
                        owner="reposcope-fixtures",
                        name=r.name,
                        commit_sha=r.head,
                        commit_date=r.head_date,
                        ref="main",
                    )
                    for k, r in self.repos
                ),
                head_date=self.head_date,
                config_hash="0" * 64,
                pipeline_version=CONFIG.pipeline_version,
                tool_versions={"git": "fixture"},
                coverage=CoverageSummary(
                    languages=tuple(
                        LanguageCoverage(
                            language=r.language, tier=r.tier, files=r.files, code_lines=r.code_lines
                        )
                        for r in self.out[Key.COVERAGE_PARSE].rows
                    ),  # type: ignore[attr-defined]
                    import_resolution_rate=self.out[Key.COVERAGE_IMPORTS].resolution_rate,  # type: ignore[attr-defined]
                    gaps=gaps,
                ),
                llm_usage=usage,
            ),
            overall=overall.model_copy(
                update={
                    "verdict": verdict,
                    "trend": Trend(delta_score=None, direction=None, within_noise=True),
                }
            ),
            dimensions=self.scores.dimensions,
            top_findings=ranked_fps.top,
            plan=plan,
            architecture=ArchitectureSummary(
                style="layered",
                confidence=round(self.conformance * 0.9, 6),
                alternatives=(StyleAlternative(style="hexagonal", fit=0.31),),
                layers=("presentation", "application", "persistence", "domain"),
                module_count=len(self.modules),
            ),
            narrative=narrative,
            management_summary=summary,
            calibration=CalibrationSummary(statement="Zu wenig Historie für eine Kalibrierung (Fixture)."),
            views=ViewRefs(keys=tuple(view_keys)),
        )
        self.put(Key.REPORT, report)
        self.views(report, ranked_fps, by_fp, usage, plan)
        self.parquet()

    def card(self, f: Finding, rank: int | None = None) -> v.FindingCardData:
        return v.FindingCardData(
            fingerprint=f.fingerprint,
            rank=rank,
            rule_id=f.rule_id,
            title=f.title,
            summary=f.summary,
            dimension=f.dimension,
            severity=f.severity,
            is_candidate=f.is_candidate,
            impact=next((i for i in f.impact if i.dimension == "overall"), None),
            effort=f.effort,
            primary_entity=f.entity_ids[0],
            primary_span=f.primary_span,
        )

    def views(
        self,
        report: Report,
        ranked: RankedFingerprints,
        by_fp: dict[str, Finding],
        usage: LlmUsageSummary,
        plan: MeasurePlan,
    ) -> None:
        cards = [self.card(by_fp[fp], i) for i, fp in enumerate(ranked.top, start=1)]
        self.put(
            Key.VIEW_OVERVIEW,
            v.OverviewView(
                hero=v.Hero(
                    overall=report.overall,
                    grade_label=GRADE_LABELS[report.overall.grade],
                    management_summary=report.management_summary,
                    commit_sha=self.head_sha,
                    commit_date=self.head_date,
                    coverage=report.meta.coverage,
                ),
                dimensions=report.dimensions,
                top_findings=tuple(cards),
                plan_teaser=v.PlanTeaser(
                    statement=plan.statement,
                    from_grade=report.overall.grade,
                    to_grade=Grade(plan.grade_path[-1]) if plan.grade_path else None,
                    measure_count=len(plan.measures),
                    matrix=plan.matrix,
                ),
                mini_map_view_key=self.graph_key,
                drift_teaser=v.DriftTeaser(bad=1, good=0, since_label="03/2025") if not self.system else None,
            ),
        )
        facet = lambda values: tuple(
            v.FacetCount(value=k, count=n) for k, n in sorted(Counter(values).items())
        )
        self.put(
            Key.VIEW_FINDINGS_INDEX,
            v.FindingsIndexView(
                total=len(self.ranked),
                dimensions=facet(f.dimension.value for f in self.ranked),
                severities=facet(f.severity.value for f in self.ranked),
                rules=facet(f.rule_id for f in self.ranked),
                modules=facet(e for f in self.ranked for e in f.entity_ids if e.startswith("module:")),
                candidates=sum(1 for f in self.ranked if f.is_candidate),
            ),
        )
        for d in report.dimensions:
            self.put(
                Key.dimension_view(d.dimension.value),
                v.DimensionView(
                    score=d,
                    sub_metrics=(),
                    findings=tuple(self.card(f) for f in self.ranked if f.dimension is d.dimension),
                    not_iso_note="zusätzlich, nicht Teil von ISO/IEC 25010"
                    if d.dimension is Dimension.KNOWLEDGE
                    else None,
                ),
            )
        self.put(
            Key.VIEW_METHODOLOGY,
            v.MethodologyView(
                metrics=tuple(CATALOG.metrics.values()),
                rules=tuple(
                    v.RuleSummary(
                        id=r.id,
                        title=r.title_template,
                        dimension=str(r.dimension),
                        module=r.module,
                        literature=r.literature,
                        one_liner=r.explain.one_liner,
                    )
                    for r in CATALOG.rules.values()
                ),
                tool_versions=report.meta.tool_versions,
                determinism="Gleicher Commit, gleiche Konfiguration und gleiche Tool-Versionen ergeben ein byte-identisches Report-JSON.",
                security_promise="Es wurde kein Code des analysierten Repositorys ausgeführt.",
                calibration=report.calibration,
                coverage=report.meta.coverage,
                literature=tuple(
                    v.LiteratureView(id=e.id, citation=e.citation) for e in CATALOG.literature.values()
                ),
                llm_usage=usage,
            ),
        )
        self.put(
            Key.VIEW_ARCHITECTURE_STYLE,
            v.ArchitectureStyleView(
                banner=v.StyleBanner(
                    style="layered",
                    confidence=report.architecture.confidence,
                    alternatives=(("hexagonal", 0.31),),
                    why="Dateinamen-Konventionen ordnen die meisten Dateien den Schichten presentation → application → persistence → domain zu.",
                    rule_source="template",
                )
            ),
        )
        layer_modules: dict[str, set[str]] = defaultdict(set)
        for fid, layer in self.file_layers.items():
            if (m := self.module_of(fid[5:])) is not None:
                layer_modules[layer.value].add(m)
        self.put(
            Key.VIEW_ARCHITECTURE_LAYERS,
            v.ArchitectureLayersView(
                layers=tuple(
                    v.LayerBand(
                        layer=l.value,
                        modules=tuple(sorted(layer_modules[l.value])),
                        file_count=sum(1 for x in self.file_layers.values() if x is l),
                        violations_out=sum(
                            1 for s, _d, _i in self.violations if self.file_layers.get(file_id(s)) is l
                        ),
                    )
                    for l in (Layer.PRESENTATION, Layer.APPLICATION, Layer.PERSISTENCE, Layer.DOMAIN)
                ),
                violation_finding_fingerprints=tuple(
                    f.fingerprint for f in self.ranked if f.rule_id == "ARCH-003"
                ),
            ),
        )
        cyc = {m for c in self.cycles for m in c}
        self.put(
            Key.VIEW_ARCHITECTURE_INSIGHTS,
            v.ArchitectureInsightsView(
                area_matrix=tuple(
                    v.AreaCell(source=s, target=d, weight=e.weight, in_cycle=s in cyc and d in cyc)
                    for (s, d), e in sorted(self.module_edges.items())
                ),
                heaviest_modules=tuple(
                    v.EntityRow(
                        entity_id=m,
                        label=m.rsplit(":", 1)[1],
                        values={"loc_code": float(sum(self.loc[p] for p in ps))},
                    )
                    for m, ps in sorted(
                        self.modules.items(), key=lambda kv: -sum(self.loc[p] for p in kv[1])
                    )[:5]
                ),
                cycles=tuple(
                    v.CycleOverview(
                        members=c,
                        is_runtime=True,
                        finding_fingerprint=next(
                            (f.fingerprint for f in self.ranked if f.rule_id == "ARCH-001"), None
                        ),
                    )
                    for c in self.cycles
                ),
                attention=tuple(cards[:3]),
            ),
        )
        self.put(
            Key.VIEW_HOTSPOTS,
            v.HotspotsView(
                hotspots=self.out[Key.EVOLUTION_HOTSPOTS].hotspots,  # type: ignore[attr-defined]
                pareto_statement="20 % des Codes ziehen 50 % der Änderungen an.",
                calibration=self.out[Key.EVOLUTION_CALIBRATION],  # type: ignore[arg-type]
                color_metrics=("hotspot_score", "revisions_12m"),
            ),
        )
        self.put(
            Key.VIEW_QUALITY_COMPLEXITY,
            v.QualityComplexityView(
                profiles=self.out[Key.COMPLEXITY_PROFILE].profiles,  # type: ignore[attr-defined]
                duplicated_line_share=0.0,
                near_duplicate_rate=0.0,
            ),
        )
        self.put(
            Key.VIEW_QUALITY_LINT,
            v.QualityLintView(
                mode="baseline",
                tools_not_applicable={"ruff": "keine Python-Dateien"},
                curated_rule_fingerprints=tuple(f.fingerprint for f in self.ranked if f.rule_id == "PAT-001"),
            ),
        )
        ts = self.out[Key.TESTS_SUMMARY]
        self.put(
            Key.VIEW_QUALITY_TESTS,
            v.QualityTestsView(
                test_ratio=ts.test_ratio,
                static_reference_share=ts.static_reference_share,  # type: ignore[attr-defined]
                no_coverage_note="Statisch geschätzte Testreferenzierung – keine Coverage.",
            ),
        )
        self.put(
            Key.VIEW_CARE,
            v.CareView(
                style_consistency=1.0,
                lint_density_per_kloc=0.0,
                dead_code_fingerprints=tuple(f.fingerprint for f in self.ranked if f.rule_id == "MNT-001"),
            ),
        )
        self.put(
            Key.VIEW_SECURITY,
            v.SecurityView(vulnerabilities=(), coverage_notes=("OSV im Fixture nicht abgefragt",)),
        )
        self.put(
            Key.VIEW_TEAM,
            v.TeamView(
                truck_factor=self.out[Key.KNOWLEDGE_SUMMARY].truck_factor,  # type: ignore[attr-defined]
                modules=self.out[Key.KNOWLEDGE_SUMMARY].modules,  # type: ignore[attr-defined]
                proxy_note="Sozio-technische Kongruenz ist ein Proxy aus gemeinsamen Änderungen.",
            ),
        )
        self.put(Key.VIEW_DEPENDENCIES, v.DependenciesView(packages=self.out[Key.DEPS_INVENTORY].packages))  # type: ignore[attr-defined]
        self.put(
            Key.VIEW_DATAFLOW,
            v.DataflowView(
                flows=tuple(
                    v.DataflowEntry(
                        entity_id=f.entity_id,
                        entity_name=f.entity_name,
                        reach=f.reach,
                        layers={x.layer: x.files for x in f.layers},
                        endpoints=self.contracts.endpoints,
                        leaks=f.entity_leaks,
                    )
                    for f in self.out[Key.CONTRACTS_DATAFLOW].flows
                )
            ),
        )  # type: ignore[attr-defined]
        self.put(
            Key.VIEW_PLAN,
            v.PlanView(
                measures=plan.measures,
                steps=plan.steps,
                grade_path=plan.grade_path,
                statement=plan.statement,
                matrix=plan.matrix,
                simulator_available=True,
                assumptions_note="Erwartete Wirkung (Simulation); Annahmen je Maßnahme.",
            ),
        )
        self.put(
            Key.VIEW_LLM_USAGE, v.LlmUsageView(usage=usage, previews=self.out[Key.JUDGE_PREVIEWS].previews)
        )  # type: ignore[attr-defined]
        repos = (
            [
                SystemRepo(
                    key=k,
                    entity_id=f"repo:{k}",
                    role="backend" if "backend" in r.name else "frontend",
                    code_lines=sum(self.loc[p] for p in self.analyzed() if self.repo_of[p] == k),
                )
                for k, r in self.repos
            ]
            if self.system
            else []
        )
        connections = []
        if self.system:
            items = tuple(
                ConnectionItem(
                    label=f"{c.method} {c.route}",
                    source=c.span,
                    target=next(
                        (
                            e.span
                            for m in self.contracts.matches
                            if m.call_id == c.id
                            for e in self.contracts.endpoints
                            if e.id == m.endpoint_id
                        ),
                        None,
                    ),
                    status="broken" if c.id in self.contracts.broken_calls else "ok",
                )
                for c in self.contracts.calls
            )
            connections = [
                SystemConnection(
                    kind=ConnectionKind.HTTP,
                    source_repo="frontend",
                    target_repo="backend",
                    count=len(items),
                    items=items,
                ),
                SystemConnection(
                    kind=ConnectionKind.LIBRARY,
                    source_repo="frontend",
                    target_repo="backend",
                    count=1,
                    items=(ConnectionItem(label="@petshop/shared-model", status="version_drift"),),
                ),
                SystemConnection(
                    kind=ConnectionKind.INFRA,
                    source_repo="frontend",
                    target_repo="backend",
                    count=1,
                    items=(ConnectionItem(label="http://backend:8080/api"),),
                ),
            ]
            self.put(Key.SYSTEM_GRAPH, SystemGraph(repos=tuple(repos), connections=tuple(connections)))
        self.put(
            Key.VIEW_SYSTEM,
            v.SystemView(
                repos=tuple(repos),
                connections=tuple(connections),
                findings=tuple(self.card(f) for f in self.ranked if f.scope == "system"),
            ),
        )
        if not self.system:
            series_points = tuple(
                SeriesPoint(snapshot_sha=s.sha, date=s.date, value=float(self.loc_at(s)))
                for s in self.snapshots
            )
            score_points = tuple(
                SeriesPoint(
                    snapshot_sha=s.sha,
                    date=s.date,
                    value=round(report.overall.score - 2 * (len(self.snapshots) - 1 - i), 6),
                )
                for i, s in enumerate(self.snapshots)
            )
            timeline = TimelineSeriesSet(
                series=(
                    TimelineSeries(metric_id="loc_code", points=series_points),
                    TimelineSeries(metric_id="score:overall", points=score_points),
                ),
                events=(EventMarker(date=CUTOFF, kind="cutoff", label="01.03.2025"),),
            )
            self.put(Key.TIMELINE_SERIES, timeline)
            band = BaselineBand(
                metric_id="loc_code",
                median=series_points[0].value or 0.0,
                lower=(series_points[0].value or 0.0) * 0.95,
                upper=(series_points[0].value or 0.0) * 1.05,
                points=1,
            )
            drift = DriftReport(
                cutoff_sha=next((s.sha for s in self.snapshots if "cutoff" in s.markers), None),
                metrics=(
                    MetricDrift(
                        metric_id="loc_code",
                        band=band,
                        status="neutral",
                        delta_vs_baseline=(series_points[-1].value or 0) - band.median,
                    ),
                ),
                modules=tuple(
                    ModuleDrift(
                        module_id=m,
                        metric_id="loc_code",
                        before=None,
                        after=float(sum(self.loc[p] for p in ps)),
                        delta=None,
                    )
                    for m, ps in sorted(self.modules.items())
                ),
                api_stability=ApiStability(added=(), removed=()),
            )
            self.put(Key.TIMELINE_DRIFT, drift)
            self.put(
                Key.VIEW_TIMELINE,
                v.TimelineView(
                    series=timeline.series,
                    drift=drift.metrics,
                    module_drift=drift.modules,
                    api_stability=drift.api_stability,
                    score_series=timeline.series[1],
                    cutoff_label="01.03.2025",
                ),
            )

    def loc_at(self, snapshot: SnapshotRef) -> int:
        total = 0
        changes: dict[str, int] = {}
        for c in sorted(self.commits, key=lambda c: c.committer_date):
            if c.committer_date > snapshot.date:
                break
            for f in c.files:
                changes[f.path] = changes.get(f.path, 0) + (f.added or 0) - (f.deleted or 0)
        for path, n in changes.items():
            if path in self.files and self.files[path].is_source:
                total += max(0, n)
        return total

    def parquet(self) -> None:
        rows = []
        for key in sorted(k for k in self.out if k.startswith("metrics/")):
            table = self.out[key]
            assert isinstance(table, MetricTable)
            rows.extend(
                (r.entity_id, r.entity_id.split(":", 1)[0], r.metric_id, r.value, table.step_id)
                for r in table.rows
            )
        rows.sort(key=lambda r: (r[2], r[1], r[0], r[4]))
        table = pa.table(
            {
                "node": [r[0] for r in rows],
                "level": [r[1] for r in rows],
                "metric": [r[2] for r in rows],
                "value": pa.array([r[3] for r in rows], type=pa.float64()),
                "pct": pa.array([None] * len(rows), type=pa.float64()),
                "step": [r[4] for r in rows],
            }
        )
        sink = io.BytesIO()
        pq.write_table(table, sink, compression="zstd", write_statistics=False)
        self.put(
            Key.EXPORT_METRICS_PARQUET,
            BinaryArtifact(media_type="application/vnd.apache.parquet", data=sink.getvalue()),
        )


def expected_keys(kind: str) -> set[str]:
    """Exact catalog keys a fixture set must contain (patterns excluded)."""
    keys = set()
    for spec in STEP_SPECS:
        if kind not in spec.analysis_kinds:
            continue
        keys.update(k for k in spec.provides if "*" not in k)
    if kind == "system":
        keys.update(SYSTEM_MERGED_KEYS)
    return keys


def write_set(name: str, artifacts: dict[str, BaseModel], out: Path) -> None:
    target = out / name
    if target.exists():
        shutil.rmtree(target)
    for key, model in sorted(artifacts.items()):
        path = target / key_to_filename(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(model, BinaryArtifact):
            path.write_bytes(model.data)
        else:
            path.write_bytes(canonical_json(model) + b"\n")


def build_all(out: Path = OUT) -> dict[str, dict[str, BaseModel]]:
    results: dict[str, dict[str, BaseModel]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        repos_dir = Path(tmp) / "repos"
        specs = all_repo_specs()
        loaded = {}
        for repo_name in sorted({r for members in SETS.values() for _k, r in members}):
            loaded[repo_name] = load_repo(
                repo_name, build_repo(specs[repo_name], repos_dir), Path(tmp) / "scratch"
            )
        for set_name, members in SETS.items():
            builder = SetBuilder(set_name, [(key, loaded[r]) for key, r in members])
            artifacts = builder.build()
            kind = "system" if len(members) > 1 else "repo"
            missing = expected_keys(kind) - set(artifacts)
            if missing:
                raise RuntimeError(f"{set_name}: missing fixture artifacts {sorted(missing)}")
            write_set(set_name, artifacts, out)
            results[set_name] = artifacts
    return results


def main() -> int:
    built = build_all()
    for name, artifacts in built.items():
        print(f"{name}: {len(artifacts)} artifacts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
