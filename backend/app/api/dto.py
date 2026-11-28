"""API DTOs (Abschnitt 16). Same ``Model`` base as the domain → camelCase JSON via the alias generator.
Domain models (reports, findings, views) are returned directly; these DTOs cover requests and the metadata
records that are not artifacts."""

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.domain.models.common import Model, NonEmptyStr
from app.domain.models.findings import Finding
from app.domain.models.graph import Edge, Entity
from app.domain.models.measures import Measure
from app.domain.models.metrics import MetricDef, MetricRow
from app.ports.metadata import AnalysisRecord, ExportRecord, JobRecord, ProjectRecord, RepositoryRecord

RepoRoleDto = Literal["frontend", "backend", "library", "service", "monorepo", "other"]


class RepoIn(Model):
    url: NonEmptyStr
    key: str | None = None
    role: RepoRoleDto | None = None


class ProjectIn(Model):
    name: NonEmptyStr
    repos: list[RepoIn] = Field(min_length=1)


class ProjectPatch(Model):
    name: str | None = None
    settings: dict[str, Any] | None = None
    archived: bool | None = None


class AnalysisRequest(Model):
    repo_key: str | None = None
    ref: str | None = None
    sha: str | None = None


class AnalysisRequestOut(Model):
    job_ids: list[str]
    analysis_ids: list[str]
    system_job_id: str | None
    system_analysis_id: str | None
    deduplicated: list[str]


class RepositoryOut(Model):
    id: str
    key: str
    url: str
    host: str
    owner: str
    repo: str
    role: str
    default_branch: str | None

    @classmethod
    def of(cls, r: RepositoryRecord) -> "RepositoryOut":
        return cls(
            id=r.id,
            key=r.key,
            url=r.repo_url,
            host=r.host,
            owner=r.owner,
            repo=r.repo,
            role=r.role,
            default_branch=r.default_branch,
        )


class AnalysisSummaryOut(Model):
    id: str
    project_id: str
    repository_id: str | None
    repo_key: str | None
    kind: Literal["repo", "system"]
    status: str
    commit_sha: str | None
    commit_date: datetime | None
    ref: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    summary: dict[str, Any] | None
    job_id: str | None
    error: dict[str, Any] | None
    deduplicated_to: str | None = None

    @classmethod
    def of(cls, a: AnalysisRecord, repo_key: str | None) -> "AnalysisSummaryOut":
        dedup = (
            (a.error or {}).get("analysis_id") if (a.error or {}).get("reason") == "deduplicated" else None
        )
        return cls(
            id=a.id,
            project_id=a.project_id,
            repository_id=a.repository_id,
            repo_key=repo_key,
            kind=a.kind,
            status=a.status,
            commit_sha=a.commit_sha,
            commit_date=a.commit_date,
            ref=a.ref,
            created_at=a.created_at,
            started_at=a.started_at,
            finished_at=a.finished_at,
            summary=a.summary,
            job_id=a.job_id,
            error=a.error,
            deduplicated_to=dedup,
        )


class StageProgress(Model):
    stage: int
    counts: dict[str, int]


class SystemPartOut(Model):
    repository_key: str
    analysis_id: str
    commit_sha: str


class AnalysisOut(AnalysisSummaryOut):
    config_hash: str
    pipeline_version: str
    coverage: dict[str, Any] | None
    tool_versions: dict[str, str] | None
    data_snapshots: list[dict[str, Any]] | None
    robustness: dict[str, Any] | None
    system_parts: list[SystemPartOut] | None
    stages: list[StageProgress]
    views: list[str]


class ProjectOut(Model):
    id: str
    name: str
    settings: dict[str, Any]
    archived: bool
    created_at: datetime
    updated_at: datetime
    repos: list[RepositoryOut]
    latest_analyses: list[AnalysisSummaryOut]

    @classmethod
    def of(
        cls, p: ProjectRecord, repos: list[RepositoryRecord], latest: list[AnalysisSummaryOut]
    ) -> "ProjectOut":
        return cls(
            id=p.id,
            name=p.name,
            settings=p.settings,
            archived=p.archived,
            created_at=p.created_at,
            updated_at=p.updated_at,
            repos=[RepositoryOut.of(r) for r in repos],
            latest_analyses=latest,
        )


class FindingPageOut(Model):
    items: list[Finding]
    ranks: list[int]
    next_cursor: str | None
    total: int


class MeasureOut(Model):
    rank: int
    measure: Measure


class JobOut(Model):
    id: str
    type: str
    status: str
    attempts: int
    max_attempts: int
    parent_id: str | None
    result_ref: dict[str, Any] | None
    error: dict[str, Any] | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    depends_on: list[str]

    @classmethod
    def of(cls, j: JobRecord) -> "JobOut":
        error = {k: v for k, v in (j.error or {}).items() if k != "trace"} if j.error else None
        return cls(
            id=j.id,
            type=j.type,
            status=j.status,
            attempts=j.attempts,
            max_attempts=j.max_attempts,
            parent_id=j.parent_id,
            result_ref=j.result_ref,
            error=error,
            created_at=j.created_at,
            started_at=j.started_at,
            finished_at=j.finished_at,
            depends_on=list(j.depends_on),
        )


class JobAccepted(Model):
    job_id: str


class ExportIn(Model):
    type: Literal["pptx", "sarif", "report_html", "report_pdf", "report_md"]


class ExportOut(Model):
    id: str
    analysis_id: str | None
    comparison_id: str | None
    type: str
    status: str
    created_at: datetime
    download_url: str | None

    @classmethod
    def of(cls, e: ExportRecord) -> "ExportOut":
        url = f"/api/v1/exports/{e.id}/download" if e.status == "succeeded" else None
        return cls(
            id=e.id,
            analysis_id=e.analysis_id,
            comparison_id=e.comparison_id,
            type=e.type,
            status=e.status,
            created_at=e.created_at,
            download_url=url,
        )


class CompareSide(Model):
    sha: str | None = None
    ref: str | None = None
    preset: str | None = None


class ComparisonIn(Model):
    repo_key: str | None = None
    system: bool = False
    base: CompareSide
    head: CompareSide


class ComparisonAccepted(Model):
    comparison_id: str
    job_ids: list[str]


class ComparisonOut(Model):
    id: str
    project_id: str
    base_analysis_id: str
    head_analysis_id: str
    status: str
    verdict: str | None
    preset: str | None
    data: dict[str, Any] | None
    created_at: datetime
    finished_at: datetime | None


class MetricValuesOut(Model):
    metric_id: str
    definition: MetricDef | None
    rows: list[MetricRow]


class NeighbourOut(Model):
    edge: Edge
    direction: Literal["in", "out"]


class EntityDetailOut(Model):
    entity: Entity
    metrics: list[MetricRow]
    finding_fingerprints: list[str]
    neighbours: list[NeighbourOut]
    cochange_partners: list[tuple[str, float]]
    children: list[Entity]


class SearchHit(Model):
    kind: Literal["module", "file", "symbol", "endpoint", "finding", "metric", "view"]
    id: str
    label: str
    detail: str | None = None
    score: float


class SearchOut(Model):
    query: str
    hits: list[SearchHit]


class SnippetOut(Model):
    repo: str
    path: str
    start_line: int
    end_line: int
    commit_sha: str
    language: str | None
    content: str
    source: Literal["snippets", "mirror"]


class FileOut(Model):
    repo: str
    path: str
    commit_sha: str
    language: str | None
    content: str
    size_bytes: int


class LlmUsageOut(Model):
    calls: int
    cached_calls: int
    input_tokens: int
    output_tokens: int
    cost_eur: float
    cost_today_eur: float
    daily_budget_eur: float
    recent: list[dict[str, Any]]


class HealthOut(Model):
    status: Literal["ok"]
    metadata: Literal["postgres", "memory"]


class VersionOut(Model):
    product_name: str
    pipeline_version: str
    config_hash: str
    rules_version: str
    real_steps: list[str]
    stub_fixture: str | None
    tool_versions: dict[str, str]
