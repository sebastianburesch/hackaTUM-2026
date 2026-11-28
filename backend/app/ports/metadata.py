"""Metadata persistence ports (Abschnitt 10). Implemented by ``adapters/postgres`` (production) and
``adapters/memory`` (tests, fixture export). Records are plain dataclasses; fachliche data live in the CAS."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

from app.domain.models.findings import Finding, Snippet
from app.domain.models.measures import Measure

AnalysisStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
JobStatus = Literal[
    "queued", "running", "succeeded", "failed", "cancel_requested", "cancelled", "deduplicated"
]
StepStatus = Literal["succeeded", "failed", "skipped", "cached", "not_applicable", "stubbed"]
RepoRole = Literal["frontend", "backend", "library", "service", "monorepo", "other"]
JobType = Literal[
    "analyze",
    "parse_blobs",
    "system",
    "compare",
    "export_pptx",
    "export_sarif",
    "export_report",
    "judge_finding",
    "robustness_check",
    "refresh_check",
]
TERMINAL_JOB_STATUSES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled", "deduplicated"})


@dataclass(frozen=True)
class ProjectRecord:
    id: str
    name: str
    settings: dict[str, Any]
    archived: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class RepositoryRecord:
    id: str
    project_id: str
    key: str
    repo_url: str
    host: str
    owner: str
    repo: str
    default_branch: str | None
    role: RepoRole
    created_at: datetime


@dataclass(frozen=True)
class SystemPart:
    repository_key: str
    analysis_id: str
    commit_sha: str


@dataclass(frozen=True)
class AnalysisRecord:
    id: str
    project_id: str
    repository_id: str | None
    kind: Literal["repo", "system"]
    commit_sha: str | None
    commit_date: datetime | None
    ref: str | None
    system_parts: tuple[SystemPart, ...] | None
    system_key: str | None
    config_hash: str
    pipeline_version: str
    status: AnalysisStatus
    summary: dict[str, Any] | None
    coverage: dict[str, Any] | None
    tool_versions: dict[str, str] | None
    data_snapshots: list[dict[str, Any]] | None
    robustness: dict[str, Any] | None
    error: dict[str, Any] | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    job_id: str | None = None


@dataclass(frozen=True)
class JobRecord:
    id: str
    type: JobType
    payload: dict[str, Any]
    status: JobStatus
    priority: int
    attempts: int
    max_attempts: int
    parent_id: str | None
    worker_id: str | None
    heartbeat_at: datetime | None
    run_after: datetime | None
    dedupe_key: str | None
    result_ref: dict[str, Any] | None
    error: dict[str, Any] | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True)
class StepRunRecord:
    analysis_id: str
    snapshot_sha: str | None
    step_id: str
    stage: int
    module_id: str
    status: StepStatus
    cache_key: str | None
    input_hash: str | None
    output_hash: str | None
    duration_ms: int
    tool_versions: dict[str, str]
    message: str
    started_at: datetime
    finished_at: datetime


@dataclass(frozen=True)
class ArtifactRecord:
    analysis_id: str
    snapshot_sha: str | None
    """``None`` for HISTORY-scope artifacts."""
    key: str
    content_hash: str
    path: str
    size_bytes: int
    media_type: str


@dataclass(frozen=True)
class FindingFilter:
    dimension: str | None = None
    severity: str | None = None
    module: str | None = None
    rule: str | None = None
    q: str | None = None
    candidate: bool | None = None
    verdict: str | None = None
    repo: str | None = None


@dataclass(frozen=True)
class FindingPage:
    items: tuple[tuple[int, Finding], ...]
    """(rank, finding), ordered by rank."""
    next_cursor: str | None
    total: int


@dataclass(frozen=True)
class ComparisonRecord:
    id: str
    project_id: str
    base_analysis_id: str
    head_analysis_id: str
    config_hash: str
    status: AnalysisStatus
    verdict: str | None
    data: dict[str, Any] | None
    created_at: datetime
    finished_at: datetime | None
    preset: str | None = None


@dataclass(frozen=True)
class ExportRecord:
    id: str
    analysis_id: str | None
    comparison_id: str | None
    type: Literal["pptx", "sarif", "report_html", "report_pdf", "report_md"]
    status: Literal["queued", "running", "succeeded", "failed"]
    path: str | None
    created_at: datetime
    job_id: str | None = None


@dataclass(frozen=True)
class LlmCallRecord:
    id: str
    analysis_id: str | None
    comparison_id: str | None
    purpose: str
    prompt_hash: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_eur: float
    cached: bool
    valid: bool
    retried: bool
    rejection_reason: str | None
    response: dict[str, Any] | None
    created_at: datetime


@dataclass(frozen=True)
class DataSnapshotRecord:
    id: str
    source: str
    fetched_at: datetime
    content_hash: str
    path: str
    meta: dict[str, Any] = field(default_factory=dict)


class NotFound(LookupError):
    pass


class Conflict(Exception):
    pass


class ProjectRepository(Protocol):
    def create(self, name: str, settings: dict[str, Any]) -> ProjectRecord: ...
    def get(self, project_id: str) -> ProjectRecord: ...
    def list_projects(self, include_archived: bool = False) -> Sequence[ProjectRecord]: ...
    def update(
        self,
        project_id: str,
        *,
        name: str | None = None,
        settings: dict[str, Any] | None = None,
        archived: bool | None = None,
    ) -> ProjectRecord: ...
    def delete(self, project_id: str) -> None: ...
    def add_repository(
        self, project_id: str, *, key: str, url: str, host: str, owner: str, repo: str, role: RepoRole
    ) -> RepositoryRecord: ...
    def repositories(self, project_id: str) -> Sequence[RepositoryRecord]: ...
    def repository(self, project_id: str, key: str) -> RepositoryRecord: ...
    def repository_by_id(self, repository_id: str) -> RepositoryRecord: ...
    def remove_repository(self, project_id: str, key: str) -> None: ...
    def set_default_branch(self, repository_id: str, branch: str | None) -> None: ...


class AnalysisRepository(Protocol):
    def create(
        self,
        *,
        project_id: str,
        repository_id: str | None,
        kind: Literal["repo", "system"],
        config_hash: str,
        pipeline_version: str,
        ref: str | None = None,
        commit_sha: str | None = None,
        system_parts: tuple[SystemPart, ...] | None = None,
        system_key: str | None = None,
        job_id: str | None = None,
    ) -> AnalysisRecord: ...
    def get(self, analysis_id: str) -> AnalysisRecord: ...
    def list_for_project(
        self, project_id: str, *, repository_id: str | None = None, kind: str | None = None
    ) -> Sequence[AnalysisRecord]: ...
    def find_succeeded(
        self, repository_id: str, commit_sha: str, config_hash: str
    ) -> AnalysisRecord | None: ...
    def find_succeeded_system(
        self, project_id: str, system_key: str, config_hash: str
    ) -> AnalysisRecord | None: ...
    def latest_succeeded(self, project_id: str, repository_id: str | None) -> AnalysisRecord | None: ...
    def set_commit(
        self, analysis_id: str, commit_sha: str, commit_date: datetime, ref: str | None
    ) -> None: ...
    def set_status(
        self, analysis_id: str, status: AnalysisStatus, error: dict[str, Any] | None = None
    ) -> None: ...
    def set_result(
        self,
        analysis_id: str,
        *,
        summary: dict[str, Any],
        coverage: dict[str, Any],
        tool_versions: dict[str, str],
        data_snapshots: list[dict[str, Any]],
    ) -> None: ...
    def set_robustness(self, analysis_id: str, robustness: dict[str, Any]) -> None: ...
    def set_job(self, analysis_id: str, job_id: str) -> None: ...
    def set_system(self, analysis_id: str, parts: tuple[SystemPart, ...], system_key: str) -> None: ...


class JobRepository(Protocol):
    def enqueue(
        self,
        job_type: JobType,
        payload: dict[str, Any],
        *,
        priority: int = 0,
        parent_id: str | None = None,
        depends_on: Sequence[str] = (),
        dedupe_key: str | None = None,
        max_attempts: int = 3,
        run_after: datetime | None = None,
    ) -> JobRecord:
        """Returns the existing active job if ``dedupe_key`` is queued/running already. Sends ``jobs_new``."""
        ...

    def find_active(self, dedupe_key: str) -> JobRecord | None:
        """The queued/running job with this dedupe key, if any."""
        ...

    def claim(self, worker_id: str, only_children_of: str | None = None) -> JobRecord | None:
        """``FOR UPDATE SKIP LOCKED`` claim; jobs with unfinished dependencies are not claimable (system jobs
        only wait until all dependencies are terminal)."""
        ...

    def heartbeat(self, job_id: str, worker_id: str) -> bool: ...
    def complete(
        self,
        job_id: str,
        worker_id: str,
        status: Literal["succeeded", "failed", "cancelled", "deduplicated"],
        *,
        result_ref: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
    ) -> None:
        """Final state. A final ``failed`` fails non-system dependents with ``dependency_failed``.
        A ``failed`` with attempts left is re-queued (``run_after`` backoff)."""
        ...

    def release(self, job_id: str, worker_id: str) -> None:
        """SIGTERM: back to ``queued`` without counting the attempt."""
        ...

    def reap(self, stale_after_s: int) -> Sequence[str]:
        """Re-queue (or fail after ``max_attempts``) running jobs whose heartbeat is older than the threshold."""
        ...

    def request_cancel(self, job_id: str) -> JobRecord: ...
    def is_cancel_requested(self, job_id: str) -> bool: ...
    def get(self, job_id: str) -> JobRecord: ...
    def children(self, parent_id: str) -> Sequence[JobRecord]: ...
    def dependencies(self, job_id: str) -> Sequence[JobRecord]: ...
    def wait_for_new(self, timeout_s: float) -> None:
        """Block until ``NOTIFY jobs_new`` or timeout (polling fallback every 5 s)."""
        ...


class StepRunRepository(Protocol):
    def record(self, run: StepRunRecord) -> None: ...
    def list_for_analysis(self, analysis_id: str) -> Sequence[StepRunRecord]: ...


class StepCacheRepository(Protocol):
    def get(self, cache_key: str) -> dict[str, str] | None:
        """Output key → content hash."""
        ...

    def put(self, cache_key: str, step_id: str, step_version: str, outputs: dict[str, str]) -> None: ...


class ArtifactIndex(Protocol):
    def put(self, record: ArtifactRecord) -> None: ...
    def get(self, analysis_id: str, snapshot_sha: str | None, key: str) -> ArtifactRecord | None: ...
    def list_for_analysis(
        self, analysis_id: str, snapshot_sha: str | None = None
    ) -> Sequence[ArtifactRecord]: ...
    def delete_for_analysis(self, analysis_id: str) -> None: ...


class FindingRepository(Protocol):
    def replace(self, analysis_id: str, ranked: Sequence[tuple[int, Finding]]) -> None: ...
    def query(self, analysis_id: str, flt: FindingFilter, cursor: str | None, limit: int) -> FindingPage: ...
    def get(self, analysis_id: str, fingerprint: str) -> tuple[int, Finding] | None: ...


class MeasureRepository(Protocol):
    def replace(self, analysis_id: str, measures: Sequence[tuple[int, Measure]]) -> None: ...
    def list_for_analysis(self, analysis_id: str) -> Sequence[tuple[int, Measure]]: ...


class SnippetRepository(Protocol):
    def put_many(self, analysis_id: str, snippets: Sequence[Snippet]) -> None: ...
    def find(self, analysis_id: str, repo: str, path: str, start: int, end: int) -> Snippet | None:
        """A stored snippet covering [start, end] completely."""
        ...


class ComparisonRepository(Protocol):
    def create(
        self,
        *,
        project_id: str,
        base_analysis_id: str,
        head_analysis_id: str,
        config_hash: str,
        preset: str | None,
    ) -> ComparisonRecord: ...
    def get(self, comparison_id: str) -> ComparisonRecord: ...
    def find(
        self, base_analysis_id: str, head_analysis_id: str, config_hash: str
    ) -> ComparisonRecord | None: ...
    def set_result(
        self, comparison_id: str, status: str, verdict: str | None, data: dict[str, Any] | None
    ) -> None: ...


class ExportRepository(Protocol):
    def create(
        self, *, analysis_id: str | None, comparison_id: str | None, export_type: str, job_id: str | None
    ) -> ExportRecord: ...
    def get(self, export_id: str) -> ExportRecord: ...
    def set_result(self, export_id: str, status: str, path: str | None) -> None: ...


class LlmCallRepository(Protocol):
    def record(self, call: LlmCallRecord) -> None: ...
    def find_valid(self, prompt_hash: str) -> LlmCallRecord | None: ...
    def cost_since(self, since: datetime) -> float: ...
    def recent(self, *, analysis_id: str | None = None, limit: int = 200) -> Sequence[LlmCallRecord]: ...


class DataSnapshotRepository(Protocol):
    def put(self, record: DataSnapshotRecord) -> None: ...
    def get(self, snapshot_id: str) -> DataSnapshotRecord: ...


@dataclass(frozen=True)
class Metadata:
    """All metadata repositories of one backend (Postgres or in-memory)."""

    projects: ProjectRepository
    analyses: AnalysisRepository
    jobs: JobRepository
    step_runs: StepRunRepository
    step_cache: StepCacheRepository
    artifacts: ArtifactIndex
    findings: FindingRepository
    measures: MeasureRepository
    snippets: SnippetRepository
    comparisons: ComparisonRepository
    exports: ExportRepository
    llm_calls: LlmCallRepository
    data_snapshots: DataSnapshotRepository
