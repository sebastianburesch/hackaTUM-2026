"""``StepContext``: everything a step may use (Abschnitt 12.2). Steps get I/O only through it."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from structlog.typing import FilteringBoundLogger

from app.domain.determinism import HeadClock
from app.domain.models.common import CodeSpan, CoverageNote, LineSpan
from app.domain.models.rules import RuleCatalog
from app.domain.models.timeline import SnapshotRef
from app.pipeline.language import LanguageRegistry
from app.ports.artifacts import ArtifactReader
from app.ports.git import GitPort
from app.ports.services import BlobCache, DataSnapshotPort, LinkProvider, LlmClient, ProgressReporter
from app.ports.tools import ToolRunner

if TYPE_CHECKING:
    from app.pipeline.findings import FindingBuilderFactory

MAX_SOURCE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class AnalysisRef:
    id: str
    kind: Literal["repo", "system"]
    project_id: str
    repo_key: str
    """``""`` in single-repo analyses without key; the repository key otherwise."""
    head_sha: str
    """System analyses: the ``system_key``."""
    config_hash: str
    repository_id: str | None = None
    repo_url: str | None = None
    system_parts: tuple[tuple[str, str, str], ...] = ()
    """System analyses: (repository key, analysis ID, commit SHA), sorted by key."""


@dataclass(frozen=True)
class RunInfo:
    """Deterministic run information steps may use in their output (never wall-clock data)."""

    coverage_notes: tuple[CoverageNote, ...]
    """Coverage gaps recorded so far (sorted by step ID)."""
    stubbed_keys: tuple[str, ...]
    tool_versions: Mapping[str, str]
    pipeline_version: str
    locale: str
    product_name: str


@dataclass(frozen=True)
class StepContext:
    analysis: AnalysisRef
    snapshot: SnapshotRef
    workdir: Path | None
    """Read-only checkout (``None`` for scope HISTORY and for ``kind=system``)."""
    mirror: Path | None
    scratch: Path
    inputs: ArtifactReader
    tools: ToolRunner
    git: GitPort | None
    """``None`` in system analyses (no single mirror)."""
    llm: LlmClient
    data: DataSnapshotPort
    links: LinkProvider
    blobs: BlobCache
    languages: LanguageRegistry
    rules: RuleCatalog
    findings: "FindingBuilderFactory"
    progress: ProgressReporter
    clock: HeadClock
    seed: int
    log: FilteringBoundLogger
    run: RunInfo
    step_id: str
    extra_env: Mapping[str, str] = field(default_factory=dict)
    system_inputs: Mapping[str, ArtifactReader] = field(default_factory=dict)
    """System analyses only: repository key → read-only reader of that repo analysis (for ``system.merge``)."""

    @property
    def commit_sha(self) -> str:
        return self.snapshot.sha

    def span(self, path: str, line_span: LineSpan) -> CodeSpan:
        """CodeSpan for the current snapshot. In system analyses paths carry the repository key as first
        segment; the span then gets that key and the repository's own commit SHA."""
        if self.analysis.kind == "system":
            key = path.split("/", 1)[0]
            shas = {part_key: sha for part_key, _, sha in self.analysis.system_parts}
            if key not in shas:
                raise ValueError(f"system path {path!r} does not start with a repository key")
            return CodeSpan.at(path, line_span, shas[key], key)
        return CodeSpan.at(path, line_span, self.snapshot.sha)

    def read_source(self, path: str, max_bytes: int = MAX_SOURCE_BYTES) -> bytes:
        """Read a file of the checkout. The path must stay inside the workdir (no ``..``, no absolute paths,
        symlinks are checked out as plain files)."""
        if self.workdir is None:
            raise RuntimeError(f"step {self.step_id} has no workdir (scope HISTORY or system analysis)")
        if path.startswith("/") or "\\" in path or any(p in ("", ".", "..") for p in path.split("/")):
            raise PermissionError(f"invalid repository path {path!r}")
        target = (self.workdir / path).resolve()
        root = self.workdir.resolve()
        if root not in target.parents:
            raise PermissionError(f"path {path!r} escapes the checkout")
        with target.open("rb") as handle:
            data = handle.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError(f"{path!r} is larger than {max_bytes} bytes")
        return data
