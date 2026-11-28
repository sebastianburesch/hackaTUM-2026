"""In-memory metadata (tests, fixture export, local experiments). Same semantics as ``adapters/postgres``
(claim order, dependencies, dedupe, heartbeat, reaper); thread-safe."""

import base64
import json
import threading
import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from app.domain.models.findings import Finding, Snippet
from app.domain.models.measures import Measure
from app.ports.metadata import (
    TERMINAL_JOB_STATUSES,
    AnalysisRecord,
    AnalysisStatus,
    ArtifactRecord,
    ComparisonRecord,
    Conflict,
    DataSnapshotRecord,
    ExportRecord,
    FindingFilter,
    FindingPage,
    JobRecord,
    JobType,
    LlmCallRecord,
    Metadata,
    NotFound,
    ProjectRecord,
    RepoRole,
    RepositoryRecord,
    StepRunRecord,
    SystemPart,
)

ACTIVE = frozenset({"queued", "running", "cancel_requested"})


def _now() -> datetime:
    return datetime.now(UTC)


def _id() -> str:
    return str(uuid.uuid4())


class _Store:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.wakeup = threading.Condition(self.lock)
        self.projects: dict[str, ProjectRecord] = {}
        self.repos: dict[str, RepositoryRecord] = {}
        self.analyses: dict[str, AnalysisRecord] = {}
        self.jobs: dict[str, JobRecord] = {}
        self.deps: dict[str, list[str]] = {}
        self.step_runs: list[StepRunRecord] = []
        self.step_cache: dict[str, dict[str, str]] = {}
        self.artifacts: dict[tuple[str, str | None, str], ArtifactRecord] = {}
        self.findings: dict[str, dict[str, tuple[int, Finding]]] = {}
        self.measures: dict[str, list[tuple[int, Measure]]] = {}
        self.snippets: dict[str, list[Snippet]] = {}
        self.comparisons: dict[str, ComparisonRecord] = {}
        self.exports: dict[str, ExportRecord] = {}
        self.llm_calls: list[LlmCallRecord] = []
        self.data_snapshots: dict[str, DataSnapshotRecord] = {}


class MemoryProjects:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def create(self, name: str, settings: dict[str, Any]) -> ProjectRecord:
        with self._s.lock:
            now = _now()
            record = ProjectRecord(_id(), name, dict(settings), False, now, now)
            self._s.projects[record.id] = record
            return record

    def get(self, project_id: str) -> ProjectRecord:
        with self._s.lock:
            try:
                return self._s.projects[project_id]
            except KeyError as exc:
                raise NotFound(f"project {project_id}") from exc

    def list_projects(self, include_archived: bool = False) -> Sequence[ProjectRecord]:
        with self._s.lock:
            items = [p for p in self._s.projects.values() if include_archived or not p.archived]
            return sorted(items, key=lambda p: (p.created_at, p.id))

    def update(
        self,
        project_id: str,
        *,
        name: str | None = None,
        settings: dict[str, Any] | None = None,
        archived: bool | None = None,
    ) -> ProjectRecord:
        with self._s.lock:
            current = self.get(project_id)
            updated = replace(
                current,
                name=name if name is not None else current.name,
                settings=settings if settings is not None else current.settings,
                archived=archived if archived is not None else current.archived,
                updated_at=_now(),
            )
            self._s.projects[project_id] = updated
            return updated

    def delete(self, project_id: str) -> None:
        with self._s.lock:
            self.get(project_id)
            del self._s.projects[project_id]
            for repo_id in [r.id for r in self._s.repos.values() if r.project_id == project_id]:
                del self._s.repos[repo_id]

    def add_repository(
        self, project_id: str, *, key: str, url: str, host: str, owner: str, repo: str, role: RepoRole
    ) -> RepositoryRecord:
        with self._s.lock:
            self.get(project_id)
            for existing in self._s.repos.values():
                if existing.project_id == project_id and (existing.key == key or existing.repo_url == url):
                    raise Conflict(f"repository {key!r} or {url!r} already exists in the project")
            record = RepositoryRecord(_id(), project_id, key, url, host, owner, repo, None, role, _now())
            self._s.repos[record.id] = record
            return record

    def repositories(self, project_id: str) -> Sequence[RepositoryRecord]:
        with self._s.lock:
            return sorted(
                (r for r in self._s.repos.values() if r.project_id == project_id), key=lambda r: r.key
            )

    def repository(self, project_id: str, key: str) -> RepositoryRecord:
        with self._s.lock:
            for record in self._s.repos.values():
                if record.project_id == project_id and record.key == key:
                    return record
            raise NotFound(f"repository {key} in project {project_id}")

    def repository_by_id(self, repository_id: str) -> RepositoryRecord:
        with self._s.lock:
            try:
                return self._s.repos[repository_id]
            except KeyError as exc:
                raise NotFound(f"repository {repository_id}") from exc

    def remove_repository(self, project_id: str, key: str) -> None:
        with self._s.lock:
            record = self.repository(project_id, key)
            del self._s.repos[record.id]

    def set_default_branch(self, repository_id: str, branch: str | None) -> None:
        with self._s.lock:
            self._s.repos[repository_id] = replace(
                self.repository_by_id(repository_id), default_branch=branch
            )


class MemoryAnalyses:
    def __init__(self, store: _Store) -> None:
        self._s = store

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
    ) -> AnalysisRecord:
        with self._s.lock:
            record = AnalysisRecord(
                id=_id(),
                project_id=project_id,
                repository_id=repository_id,
                kind=kind,
                commit_sha=commit_sha,
                commit_date=None,
                ref=ref,
                system_parts=system_parts,
                system_key=system_key,
                config_hash=config_hash,
                pipeline_version=pipeline_version,
                status="queued",
                summary=None,
                coverage=None,
                tool_versions=None,
                data_snapshots=None,
                robustness=None,
                error=None,
                created_at=_now(),
                started_at=None,
                finished_at=None,
                job_id=job_id,
            )
            self._s.analyses[record.id] = record
            return record

    def get(self, analysis_id: str) -> AnalysisRecord:
        with self._s.lock:
            try:
                return self._s.analyses[analysis_id]
            except KeyError as exc:
                raise NotFound(f"analysis {analysis_id}") from exc

    def list_for_project(
        self, project_id: str, *, repository_id: str | None = None, kind: str | None = None
    ) -> Sequence[AnalysisRecord]:
        with self._s.lock:
            items = [
                a
                for a in self._s.analyses.values()
                if a.project_id == project_id
                and (repository_id is None or a.repository_id == repository_id)
                and (kind is None or a.kind == kind)
            ]
            return sorted(items, key=lambda a: (a.created_at, a.id), reverse=True)

    def find_succeeded(self, repository_id: str, commit_sha: str, config_hash: str) -> AnalysisRecord | None:
        with self._s.lock:
            for a in self._s.analyses.values():
                if (
                    a.kind == "repo"
                    and a.repository_id == repository_id
                    and a.commit_sha == commit_sha
                    and a.config_hash == config_hash
                    and a.status == "succeeded"
                ):
                    return a
            return None

    def find_succeeded_system(
        self, project_id: str, system_key: str, config_hash: str
    ) -> AnalysisRecord | None:
        with self._s.lock:
            for a in self._s.analyses.values():
                if (
                    a.kind == "system"
                    and a.project_id == project_id
                    and a.system_key == system_key
                    and a.config_hash == config_hash
                    and a.status == "succeeded"
                ):
                    return a
            return None

    def latest_succeeded(self, project_id: str, repository_id: str | None) -> AnalysisRecord | None:
        with self._s.lock:
            items = [
                a
                for a in self._s.analyses.values()
                if a.project_id == project_id
                and a.status == "succeeded"
                and (a.repository_id == repository_id if repository_id else a.kind == "system")
            ]
            return max(items, key=lambda a: (a.finished_at or a.created_at, a.id), default=None)

    def _update(self, analysis_id: str, **changes: Any) -> None:
        with self._s.lock:
            self._s.analyses[analysis_id] = replace(self.get(analysis_id), **changes)

    def set_commit(self, analysis_id: str, commit_sha: str, commit_date: datetime, ref: str | None) -> None:
        self._update(analysis_id, commit_sha=commit_sha, commit_date=commit_date, ref=ref)

    def set_status(
        self, analysis_id: str, status: AnalysisStatus, error: dict[str, Any] | None = None
    ) -> None:
        changes: dict[str, Any] = {"status": status, "error": error}
        if status == "running":
            changes["started_at"] = _now()
        if status in ("succeeded", "failed", "cancelled"):
            changes["finished_at"] = _now()
        self._update(analysis_id, **changes)

    def set_result(
        self,
        analysis_id: str,
        *,
        summary: dict[str, Any],
        coverage: dict[str, Any],
        tool_versions: dict[str, str],
        data_snapshots: list[dict[str, Any]],
    ) -> None:
        self._update(
            analysis_id,
            summary=summary,
            coverage=coverage,
            tool_versions=tool_versions,
            data_snapshots=data_snapshots,
        )

    def set_robustness(self, analysis_id: str, robustness: dict[str, Any]) -> None:
        self._update(analysis_id, robustness=robustness)

    def set_job(self, analysis_id: str, job_id: str) -> None:
        self._update(analysis_id, job_id=job_id)

    def set_system(self, analysis_id: str, parts: tuple[SystemPart, ...], system_key: str) -> None:
        self._update(analysis_id, system_parts=parts, system_key=system_key)


class MemoryJobs:
    def __init__(self, store: _Store) -> None:
        self._s = store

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
        with self._s.lock:
            if dedupe_key is not None:
                for job in self._s.jobs.values():
                    if job.dedupe_key == dedupe_key and job.status in ("queued", "running"):
                        return job
            record = JobRecord(
                id=_id(),
                type=job_type,
                payload=dict(payload),
                status="queued",
                priority=priority,
                attempts=0,
                max_attempts=max_attempts,
                parent_id=parent_id,
                worker_id=None,
                heartbeat_at=None,
                run_after=run_after,
                dedupe_key=dedupe_key,
                result_ref=None,
                error=None,
                created_at=_now(),
                started_at=None,
                finished_at=None,
                depends_on=tuple(depends_on),
            )
            self._s.jobs[record.id] = record
            self._s.deps[record.id] = list(depends_on)
            self._s.wakeup.notify_all()
            return record

    def find_active(self, dedupe_key: str) -> JobRecord | None:
        with self._s.lock:
            for job in self._s.jobs.values():
                if job.dedupe_key == dedupe_key and job.status in ("queued", "running"):
                    return job
            return None

    def _claimable(self, job: JobRecord, only_children_of: str | None) -> bool:
        if job.status != "queued":
            return False
        if job.run_after is not None and job.run_after > _now():
            return False
        if only_children_of is not None and job.parent_id != only_children_of:
            return False
        for dep_id in self._s.deps.get(job.id, ()):
            dep = self._s.jobs.get(dep_id)
            if dep is None:
                continue
            if job.type == "system":
                if dep.status in ACTIVE:
                    return False
            elif dep.status not in ("succeeded", "deduplicated"):
                return False
        return True

    def claim(self, worker_id: str, only_children_of: str | None = None) -> JobRecord | None:
        with self._s.lock:
            candidates = [j for j in self._s.jobs.values() if self._claimable(j, only_children_of)]
            if not candidates:
                return None
            job = sorted(candidates, key=lambda j: (-j.priority, j.created_at, j.id))[0]
            now = _now()
            claimed = replace(
                job,
                status="running",
                worker_id=worker_id,
                started_at=now,
                heartbeat_at=now,
                attempts=job.attempts + 1,
            )
            self._s.jobs[job.id] = claimed
            return claimed

    def heartbeat(self, job_id: str, worker_id: str) -> bool:
        with self._s.lock:
            job = self._s.jobs.get(job_id)
            if job is None or job.worker_id != worker_id or job.status not in ("running", "cancel_requested"):
                return False
            self._s.jobs[job_id] = replace(job, heartbeat_at=_now())
            return True

    def complete(
        self,
        job_id: str,
        worker_id: str,
        status: Literal["succeeded", "failed", "cancelled", "deduplicated"],
        *,
        result_ref: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
    ) -> None:
        with self._s.lock:
            job = self.get(job_id)
            if job.worker_id != worker_id:
                raise Conflict(f"job {job_id} is not owned by {worker_id}")
            if status == "failed" and job.attempts < job.max_attempts and not (error or {}).get("permanent"):
                backoff = timedelta(seconds=min(300, 15 * 2**job.attempts))
                self._s.jobs[job_id] = replace(
                    job, status="queued", worker_id=None, error=error, run_after=_now() + backoff
                )
                self._s.wakeup.notify_all()
                return
            self._s.jobs[job_id] = replace(
                job, status=status, result_ref=result_ref, error=error, finished_at=_now()
            )
            if status == "failed":
                self._fail_dependents(job_id)
            self._s.wakeup.notify_all()

    def _fail_dependents(self, job_id: str) -> None:
        for other_id, deps in self._s.deps.items():
            other = self._s.jobs[other_id]
            if job_id in deps and other.type != "system" and other.status == "queued":
                self._s.jobs[other_id] = replace(
                    other,
                    status="failed",
                    finished_at=_now(),
                    error={"reason": "dependency_failed", "dependency": job_id},
                )
                self._fail_dependents(other_id)

    def release(self, job_id: str, worker_id: str) -> None:
        with self._s.lock:
            job = self.get(job_id)
            if job.worker_id == worker_id and job.status in ("running", "cancel_requested"):
                self._s.jobs[job_id] = replace(
                    job, status="queued", worker_id=None, attempts=max(0, job.attempts - 1)
                )
                self._s.wakeup.notify_all()

    def reap(self, stale_after_s: int) -> Sequence[str]:
        with self._s.lock:
            threshold = _now() - timedelta(seconds=stale_after_s)
            reaped = []
            for job in list(self._s.jobs.values()):
                if job.status == "running" and job.heartbeat_at is not None and job.heartbeat_at < threshold:
                    if job.attempts < job.max_attempts:
                        self._s.jobs[job.id] = replace(job, status="queued", worker_id=None)
                    else:
                        self._s.jobs[job.id] = replace(
                            job, status="failed", finished_at=_now(), error={"reason": "heartbeat_lost"}
                        )
                        self._fail_dependents(job.id)
                    reaped.append(job.id)
            if reaped:
                self._s.wakeup.notify_all()
            return reaped

    def request_cancel(self, job_id: str) -> JobRecord:
        with self._s.lock:
            job = self.get(job_id)
            if job.status == "queued":
                updated = replace(job, status="cancelled", finished_at=_now())
            elif job.status == "running":
                updated = replace(job, status="cancel_requested")
            else:
                updated = job
            self._s.jobs[job_id] = updated
            return updated

    def is_cancel_requested(self, job_id: str) -> bool:
        with self._s.lock:
            return self.get(job_id).status == "cancel_requested"

    def get(self, job_id: str) -> JobRecord:
        with self._s.lock:
            try:
                return self._s.jobs[job_id]
            except KeyError as exc:
                raise NotFound(f"job {job_id}") from exc

    def children(self, parent_id: str) -> Sequence[JobRecord]:
        with self._s.lock:
            return sorted(
                (j for j in self._s.jobs.values() if j.parent_id == parent_id),
                key=lambda j: (j.created_at, j.id),
            )

    def dependencies(self, job_id: str) -> Sequence[JobRecord]:
        with self._s.lock:
            return [self._s.jobs[d] for d in self._s.deps.get(job_id, ()) if d in self._s.jobs]

    def wait_for_new(self, timeout_s: float) -> None:
        with self._s.wakeup:
            self._s.wakeup.wait(timeout=timeout_s)


class MemoryStepRuns:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def record(self, run: StepRunRecord) -> None:
        with self._s.lock:
            self._s.step_runs.append(run)

    def list_for_analysis(self, analysis_id: str) -> Sequence[StepRunRecord]:
        with self._s.lock:
            return [r for r in self._s.step_runs if r.analysis_id == analysis_id]


class MemoryStepCache:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def get(self, cache_key: str) -> dict[str, str] | None:
        with self._s.lock:
            value = self._s.step_cache.get(cache_key)
            return dict(value) if value is not None else None

    def put(self, cache_key: str, step_id: str, step_version: str, outputs: dict[str, str]) -> None:
        with self._s.lock:
            self._s.step_cache[cache_key] = dict(outputs)


class MemoryArtifactIndex:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def put(self, record: ArtifactRecord) -> None:
        with self._s.lock:
            self._s.artifacts[(record.analysis_id, record.snapshot_sha, record.key)] = record

    def get(self, analysis_id: str, snapshot_sha: str | None, key: str) -> ArtifactRecord | None:
        with self._s.lock:
            return self._s.artifacts.get((analysis_id, snapshot_sha, key))

    def list_for_analysis(
        self, analysis_id: str, snapshot_sha: str | None = None
    ) -> Sequence[ArtifactRecord]:
        with self._s.lock:
            items = [
                r
                for (a, s, _k), r in self._s.artifacts.items()
                if a == analysis_id and (snapshot_sha is None or s == snapshot_sha)
            ]
            return sorted(items, key=lambda r: (r.snapshot_sha or "", r.key))

    def delete_for_analysis(self, analysis_id: str) -> None:
        with self._s.lock:
            for key in [k for k in self._s.artifacts if k[0] == analysis_id]:
                del self._s.artifacts[key]


def _matches(finding: Finding, flt: FindingFilter) -> bool:
    if flt.dimension and finding.dimension.value != flt.dimension:
        return False
    if flt.severity and finding.severity.value != flt.severity:
        return False
    if flt.rule and finding.rule_id != flt.rule:
        return False
    if flt.module and flt.module not in finding.entity_ids:
        return False
    if flt.candidate is not None and finding.is_candidate != flt.candidate:
        return False
    if flt.verdict and (finding.judgement is None or finding.judgement.verdict != flt.verdict):
        return False
    if flt.repo and not any(s.repo == flt.repo for s in finding.all_spans):
        return False
    if flt.q:
        needle = flt.q.lower()
        haystack = " ".join([finding.title, finding.summary, finding.rule_id, *finding.entity_ids]).lower()
        if needle not in haystack:
            return False
    return True


def encode_cursor(rank: int, fingerprint: str) -> str:
    return base64.urlsafe_b64encode(json.dumps([rank, fingerprint]).encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[int, str]:
    padded = cursor + "=" * (-len(cursor) % 4)
    rank, fingerprint = json.loads(base64.urlsafe_b64decode(padded.encode()))
    return int(rank), str(fingerprint)


class MemoryFindings:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def replace(self, analysis_id: str, ranked: Sequence[tuple[int, Finding]]) -> None:
        with self._s.lock:
            self._s.findings[analysis_id] = {f.fingerprint: (rank, f) for rank, f in ranked}

    def query(self, analysis_id: str, flt: FindingFilter, cursor: str | None, limit: int) -> FindingPage:
        with self._s.lock:
            items = sorted(
                self._s.findings.get(analysis_id, {}).values(), key=lambda x: (x[0], x[1].fingerprint)
            )
        matching = [(rank, f) for rank, f in items if _matches(f, flt)]
        if cursor:
            after = decode_cursor(cursor)
            matching_after = [(r, f) for r, f in matching if (r, f.fingerprint) > after]
        else:
            matching_after = matching
        page = matching_after[:limit]
        next_cursor = (
            encode_cursor(page[-1][0], page[-1][1].fingerprint) if len(matching_after) > limit else None
        )
        return FindingPage(items=tuple(page), next_cursor=next_cursor, total=len(matching))

    def get(self, analysis_id: str, fingerprint: str) -> tuple[int, Finding] | None:
        with self._s.lock:
            return self._s.findings.get(analysis_id, {}).get(fingerprint)


class MemoryMeasures:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def replace(self, analysis_id: str, measures: Sequence[tuple[int, Measure]]) -> None:
        with self._s.lock:
            self._s.measures[analysis_id] = list(measures)

    def list_for_analysis(self, analysis_id: str) -> Sequence[tuple[int, Measure]]:
        with self._s.lock:
            return sorted(self._s.measures.get(analysis_id, []), key=lambda m: m[0])


class MemorySnippets:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def put_many(self, analysis_id: str, snippets: Sequence[Snippet]) -> None:
        with self._s.lock:
            existing = {
                (s.repo, s.path, s.start_line, s.end_line) for s in self._s.snippets.get(analysis_id, [])
            }
            bucket = self._s.snippets.setdefault(analysis_id, [])
            for snippet in snippets:
                key = (snippet.repo, snippet.path, snippet.start_line, snippet.end_line)
                if key not in existing:
                    bucket.append(snippet)
                    existing.add(key)

    def find(self, analysis_id: str, repo: str, path: str, start: int, end: int) -> Snippet | None:
        with self._s.lock:
            for snippet in self._s.snippets.get(analysis_id, []):
                if (
                    snippet.repo == repo
                    and snippet.path == path
                    and snippet.start_line <= start
                    and snippet.end_line >= end
                ):
                    return snippet
            return None


class MemoryComparisons:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def create(
        self,
        *,
        project_id: str,
        base_analysis_id: str,
        head_analysis_id: str,
        config_hash: str,
        preset: str | None,
    ) -> ComparisonRecord:
        with self._s.lock:
            record = ComparisonRecord(
                _id(),
                project_id,
                base_analysis_id,
                head_analysis_id,
                config_hash,
                "queued",
                None,
                None,
                _now(),
                None,
                preset,
            )
            self._s.comparisons[record.id] = record
            return record

    def get(self, comparison_id: str) -> ComparisonRecord:
        with self._s.lock:
            try:
                return self._s.comparisons[comparison_id]
            except KeyError as exc:
                raise NotFound(f"comparison {comparison_id}") from exc

    def find(self, base_analysis_id: str, head_analysis_id: str, config_hash: str) -> ComparisonRecord | None:
        with self._s.lock:
            for c in self._s.comparisons.values():
                if (c.base_analysis_id, c.head_analysis_id, c.config_hash) == (
                    base_analysis_id,
                    head_analysis_id,
                    config_hash,
                ):
                    return c
            return None

    def set_result(
        self, comparison_id: str, status: str, verdict: str | None, data: dict[str, Any] | None
    ) -> None:
        with self._s.lock:
            current = self.get(comparison_id)
            self._s.comparisons[comparison_id] = replace(
                current,
                status=status,  # type: ignore[arg-type]
                verdict=verdict,
                data=data,
                finished_at=_now() if status in ("succeeded", "failed") else None,
            )


class MemoryExports:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def create(
        self, *, analysis_id: str | None, comparison_id: str | None, export_type: str, job_id: str | None
    ) -> ExportRecord:
        with self._s.lock:
            record = ExportRecord(
                _id(),
                analysis_id,
                comparison_id,
                export_type,  # type: ignore[arg-type]
                "queued",
                None,
                _now(),
                job_id,
            )
            self._s.exports[record.id] = record
            return record

    def get(self, export_id: str) -> ExportRecord:
        with self._s.lock:
            try:
                return self._s.exports[export_id]
            except KeyError as exc:
                raise NotFound(f"export {export_id}") from exc

    def set_result(self, export_id: str, status: str, path: str | None) -> None:
        with self._s.lock:
            self._s.exports[export_id] = replace(
                self.get(export_id),
                status=status,  # type: ignore[arg-type]
                path=path,
            )


class MemoryLlmCalls:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def record(self, call: LlmCallRecord) -> None:
        with self._s.lock:
            self._s.llm_calls.append(call)

    def find_valid(self, prompt_hash: str) -> LlmCallRecord | None:
        with self._s.lock:
            for call in reversed(self._s.llm_calls):
                if call.prompt_hash == prompt_hash and call.valid:
                    return call
            return None

    def cost_since(self, since: datetime) -> float:
        with self._s.lock:
            return sum(c.cost_eur for c in self._s.llm_calls if c.created_at >= since)

    def recent(self, *, analysis_id: str | None = None, limit: int = 200) -> Sequence[LlmCallRecord]:
        with self._s.lock:
            calls = [c for c in self._s.llm_calls if analysis_id is None or c.analysis_id == analysis_id]
            return sorted(calls, key=lambda c: c.created_at, reverse=True)[:limit]


class MemoryDataSnapshots:
    def __init__(self, store: _Store) -> None:
        self._s = store

    def put(self, record: DataSnapshotRecord) -> None:
        with self._s.lock:
            self._s.data_snapshots[record.id] = record

    def get(self, snapshot_id: str) -> DataSnapshotRecord:
        with self._s.lock:
            try:
                return self._s.data_snapshots[snapshot_id]
            except KeyError as exc:
                raise NotFound(f"data snapshot {snapshot_id}") from exc


def memory_metadata() -> Metadata:
    store = _Store()
    return Metadata(
        projects=MemoryProjects(store),
        analyses=MemoryAnalyses(store),
        jobs=MemoryJobs(store),
        step_runs=MemoryStepRuns(store),
        step_cache=MemoryStepCache(store),
        artifacts=MemoryArtifactIndex(store),
        findings=MemoryFindings(store),
        measures=MemoryMeasures(store),
        snippets=MemorySnippets(store),
        comparisons=MemoryComparisons(store),
        exports=MemoryExports(store),
        llm_calls=MemoryLlmCalls(store),
        data_snapshots=MemoryDataSnapshots(store),
    )


__all__ = ["TERMINAL_JOB_STATUSES", "decode_cursor", "encode_cursor", "memory_metadata"]
