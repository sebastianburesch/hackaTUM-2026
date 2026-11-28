"""Postgres implementation of the metadata ports (Abschnitt 10, 12.8). One transaction per call."""

import contextlib
import json
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import psycopg
from sqlalchemy import Engine, and_, delete, func, insert, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, RowMapping

from app.adapters.memory.metadata import decode_cursor, encode_cursor
from app.adapters.postgres import schema as t
from app.domain.models.findings import Finding, Snippet
from app.domain.models.measures import Measure
from app.ports.metadata import (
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

CLAIM_SQL = text(
    """
    UPDATE jobs
    SET status = 'running', worker_id = :worker_id, started_at = now(), heartbeat_at = now(),
        attempts = attempts + 1
    WHERE id = (
      SELECT j.id FROM jobs j
      WHERE j.status = 'queued'
        AND (j.run_after IS NULL OR j.run_after <= now())
        AND (CAST(:only_children_of AS uuid) IS NULL OR j.parent_id = CAST(:only_children_of AS uuid))
        AND NOT EXISTS (
          SELECT 1 FROM job_dependencies d JOIN jobs dep ON dep.id = d.depends_on_id
          WHERE d.job_id = j.id
            AND CASE WHEN j.type = 'system'
                     THEN dep.status IN ('queued', 'running', 'cancel_requested')
                     ELSE dep.status NOT IN ('succeeded', 'deduplicated') END)
      ORDER BY j.priority DESC, j.created_at, j.id
      FOR UPDATE SKIP LOCKED
      LIMIT 1)
    RETURNING *
    """
)


def _row_dict(row: RowMapping) -> dict[str, Any]:
    return {
        k: (str(v) if k.endswith("_id") and v is not None and not isinstance(v, str) else v)
        for k, v in row.items()
    }


def _project(row: RowMapping) -> ProjectRecord:
    r = _row_dict(row)
    return ProjectRecord(
        str(r["id"]), r["name"], r["settings"] or {}, r["archived"], r["created_at"], r["updated_at"]
    )


def _repository(row: RowMapping) -> RepositoryRecord:
    r = _row_dict(row)
    return RepositoryRecord(
        str(r["id"]),
        r["project_id"],
        r["key"],
        r["repo_url"],
        r["host"],
        r["owner"],
        r["repo"],
        r["default_branch"],
        r["role"],
        r["created_at"],
    )


def _analysis(row: RowMapping) -> AnalysisRecord:
    r = _row_dict(row)
    parts = tuple(SystemPart(**p) for p in r["system_parts"]) if r["system_parts"] else None
    return AnalysisRecord(
        id=str(r["id"]),
        project_id=r["project_id"],
        repository_id=r["repository_id"],
        kind=r["kind"],
        commit_sha=r["commit_sha"],
        commit_date=r["commit_date"],
        ref=r["ref"],
        system_parts=parts,
        system_key=r["system_key"],
        config_hash=r["config_hash"],
        pipeline_version=r["pipeline_version"],
        status=r["status"],
        summary=r["summary"],
        coverage=r["coverage"],
        tool_versions=r["tool_versions"],
        data_snapshots=r["data_snapshots"],
        robustness=r["robustness"],
        error=r["error"],
        created_at=r["created_at"],
        started_at=r["started_at"],
        finished_at=r["finished_at"],
        job_id=r["job_id"],
    )


def _job(row: RowMapping, depends_on: tuple[str, ...] = ()) -> JobRecord:
    r = _row_dict(row)
    return JobRecord(
        id=str(r["id"]),
        type=r["type"],
        payload=r["payload"] or {},
        status=r["status"],
        priority=r["priority"],
        attempts=r["attempts"],
        max_attempts=r["max_attempts"],
        parent_id=r["parent_id"],
        worker_id=r["worker_id"],
        heartbeat_at=r["heartbeat_at"],
        run_after=r["run_after"],
        dedupe_key=r["dedupe_key"],
        result_ref=r["result_ref"],
        error=r["error"],
        created_at=r["created_at"],
        started_at=r["started_at"],
        finished_at=r["finished_at"],
        depends_on=depends_on,
    )


class PgBase:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @contextmanager
    def _tx(self) -> Iterator[Connection]:
        with self._engine.begin() as conn:
            yield conn


class PgProjects(PgBase):
    def create(self, name: str, settings: dict[str, Any]) -> ProjectRecord:
        with self._tx() as c:
            row = (
                c.execute(insert(t.projects).values(name=name, settings=settings).returning(t.projects))
                .mappings()
                .one()
            )
            return _project(row)

    def get(self, project_id: str) -> ProjectRecord:
        with self._tx() as c:
            row = c.execute(select(t.projects).where(t.projects.c.id == project_id)).mappings().first()
        if row is None:
            raise NotFound(f"project {project_id}")
        return _project(row)

    def list_projects(self, include_archived: bool = False) -> Sequence[ProjectRecord]:
        query = select(t.projects).order_by(t.projects.c.created_at, t.projects.c.id)
        if not include_archived:
            query = query.where(t.projects.c.archived.is_(False))
        with self._tx() as c:
            return [_project(r) for r in c.execute(query).mappings()]

    def update(
        self,
        project_id: str,
        *,
        name: str | None = None,
        settings: dict[str, Any] | None = None,
        archived: bool | None = None,
    ) -> ProjectRecord:
        values: dict[str, Any] = {"updated_at": func.now()}
        if name is not None:
            values["name"] = name
        if settings is not None:
            values["settings"] = settings
        if archived is not None:
            values["archived"] = archived
        with self._tx() as c:
            row = (
                c.execute(
                    update(t.projects)
                    .where(t.projects.c.id == project_id)
                    .values(**values)
                    .returning(t.projects)
                )
                .mappings()
                .first()
            )
        if row is None:
            raise NotFound(f"project {project_id}")
        return _project(row)

    def delete(self, project_id: str) -> None:
        with self._tx() as c:
            if c.execute(delete(t.projects).where(t.projects.c.id == project_id)).rowcount == 0:
                raise NotFound(f"project {project_id}")

    def add_repository(
        self, project_id: str, *, key: str, url: str, host: str, owner: str, repo: str, role: RepoRole
    ) -> RepositoryRecord:
        try:
            with self._tx() as c:
                row = (
                    c.execute(
                        insert(t.repositories)
                        .values(
                            project_id=project_id,
                            key=key,
                            repo_url=url,
                            host=host,
                            owner=owner,
                            repo=repo,
                            role=role,
                        )
                        .returning(t.repositories)
                    )
                    .mappings()
                    .one()
                )
        except Exception as exc:  # unique violation → Conflict
            if "uq_repositories" in str(exc):
                raise Conflict(f"repository {key!r} or {url!r} already exists in the project") from exc
            raise
        return _repository(row)

    def repositories(self, project_id: str) -> Sequence[RepositoryRecord]:
        with self._tx() as c:
            rows = c.execute(
                select(t.repositories)
                .where(t.repositories.c.project_id == project_id)
                .order_by(t.repositories.c.key)
            ).mappings()
            return [_repository(r) for r in rows]

    def repository(self, project_id: str, key: str) -> RepositoryRecord:
        with self._tx() as c:
            row = (
                c.execute(
                    select(t.repositories).where(
                        and_(t.repositories.c.project_id == project_id, t.repositories.c.key == key)
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            raise NotFound(f"repository {key} in project {project_id}")
        return _repository(row)

    def repository_by_id(self, repository_id: str) -> RepositoryRecord:
        with self._tx() as c:
            row = (
                c.execute(select(t.repositories).where(t.repositories.c.id == repository_id))
                .mappings()
                .first()
            )
        if row is None:
            raise NotFound(f"repository {repository_id}")
        return _repository(row)

    def remove_repository(self, project_id: str, key: str) -> None:
        with self._tx() as c:
            deleted = c.execute(
                delete(t.repositories).where(
                    and_(t.repositories.c.project_id == project_id, t.repositories.c.key == key)
                )
            ).rowcount
        if deleted == 0:
            raise NotFound(f"repository {key} in project {project_id}")

    def set_default_branch(self, repository_id: str, branch: str | None) -> None:
        with self._tx() as c:
            c.execute(
                update(t.repositories)
                .where(t.repositories.c.id == repository_id)
                .values(default_branch=branch)
            )


class PgAnalyses(PgBase):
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
        parts = [p.__dict__ for p in system_parts] if system_parts else None
        with self._tx() as c:
            row = (
                c.execute(
                    insert(t.analyses)
                    .values(
                        project_id=project_id,
                        repository_id=repository_id,
                        kind=kind,
                        config_hash=config_hash,
                        pipeline_version=pipeline_version,
                        ref=ref,
                        commit_sha=commit_sha,
                        system_parts=parts,
                        system_key=system_key,
                        job_id=job_id,
                    )
                    .returning(t.analyses)
                )
                .mappings()
                .one()
            )
        return _analysis(row)

    def get(self, analysis_id: str) -> AnalysisRecord:
        with self._tx() as c:
            row = c.execute(select(t.analyses).where(t.analyses.c.id == analysis_id)).mappings().first()
        if row is None:
            raise NotFound(f"analysis {analysis_id}")
        return _analysis(row)

    def list_for_project(
        self, project_id: str, *, repository_id: str | None = None, kind: str | None = None
    ) -> Sequence[AnalysisRecord]:
        query = select(t.analyses).where(t.analyses.c.project_id == project_id)
        if repository_id is not None:
            query = query.where(t.analyses.c.repository_id == repository_id)
        if kind is not None:
            query = query.where(t.analyses.c.kind == kind)
        with self._tx() as c:
            rows = c.execute(
                query.order_by(t.analyses.c.created_at.desc(), t.analyses.c.id.desc())
            ).mappings()
            return [_analysis(r) for r in rows]

    def find_succeeded(self, repository_id: str, commit_sha: str, config_hash: str) -> AnalysisRecord | None:
        with self._tx() as c:
            row = (
                c.execute(
                    select(t.analyses).where(
                        and_(
                            t.analyses.c.kind == "repo",
                            t.analyses.c.repository_id == repository_id,
                            t.analyses.c.commit_sha == commit_sha,
                            t.analyses.c.config_hash == config_hash,
                            t.analyses.c.status == "succeeded",
                        )
                    )
                )
                .mappings()
                .first()
            )
        return _analysis(row) if row else None

    def find_succeeded_system(
        self, project_id: str, system_key: str, config_hash: str
    ) -> AnalysisRecord | None:
        with self._tx() as c:
            row = (
                c.execute(
                    select(t.analyses).where(
                        and_(
                            t.analyses.c.kind == "system",
                            t.analyses.c.project_id == project_id,
                            t.analyses.c.system_key == system_key,
                            t.analyses.c.config_hash == config_hash,
                            t.analyses.c.status == "succeeded",
                        )
                    )
                )
                .mappings()
                .first()
            )
        return _analysis(row) if row else None

    def latest_succeeded(self, project_id: str, repository_id: str | None) -> AnalysisRecord | None:
        cond = (
            (t.analyses.c.repository_id == repository_id)
            if repository_id
            else (t.analyses.c.kind == "system")
        )
        with self._tx() as c:
            row = (
                c.execute(
                    select(t.analyses)
                    .where(
                        and_(t.analyses.c.project_id == project_id, t.analyses.c.status == "succeeded", cond)
                    )
                    .order_by(t.analyses.c.finished_at.desc().nullslast(), t.analyses.c.id.desc())
                    .limit(1)
                )
                .mappings()
                .first()
            )
        return _analysis(row) if row else None

    def _update(self, analysis_id: str, **values: Any) -> None:
        with self._tx() as c:
            if (
                c.execute(update(t.analyses).where(t.analyses.c.id == analysis_id).values(**values)).rowcount
                == 0
            ):
                raise NotFound(f"analysis {analysis_id}")

    def set_commit(self, analysis_id: str, commit_sha: str, commit_date: datetime, ref: str | None) -> None:
        self._update(analysis_id, commit_sha=commit_sha, commit_date=commit_date, ref=ref)

    def set_status(
        self, analysis_id: str, status: AnalysisStatus, error: dict[str, Any] | None = None
    ) -> None:
        values: dict[str, Any] = {"status": status, "error": error}
        if status == "running":
            values["started_at"] = func.now()
        if status in ("succeeded", "failed", "cancelled"):
            values["finished_at"] = func.now()
        self._update(analysis_id, **values)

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
        self._update(analysis_id, system_parts=[p.__dict__ for p in parts], system_key=system_key)


class PgJobs(PgBase):
    def __init__(self, engine: Engine, dsn: str) -> None:
        super().__init__(engine)
        self._dsn = dsn
        self._listen_lock = threading.Lock()
        self._listener: psycopg.Connection[Any] | None = None

    def _deps(self, c: Connection, job_id: str) -> tuple[str, ...]:
        rows = c.execute(
            select(t.job_dependencies.c.depends_on_id)
            .where(t.job_dependencies.c.job_id == job_id)
            .order_by(t.job_dependencies.c.depends_on_id)
        )
        return tuple(str(r[0]) for r in rows)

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
        with self._tx() as c:
            if dedupe_key is not None:
                existing = (
                    c.execute(
                        select(t.jobs)
                        .where(
                            and_(
                                t.jobs.c.dedupe_key == dedupe_key, t.jobs.c.status.in_(("queued", "running"))
                            )
                        )
                        .with_for_update()
                    )
                    .mappings()
                    .first()
                )
                if existing is not None:
                    return _job(existing, self._deps(c, str(existing["id"])))
            row = (
                c.execute(
                    insert(t.jobs)
                    .values(
                        type=job_type,
                        payload=payload,
                        priority=priority,
                        parent_id=parent_id,
                        dedupe_key=dedupe_key,
                        max_attempts=max_attempts,
                        run_after=run_after,
                    )
                    .returning(t.jobs)
                )
                .mappings()
                .one()
            )
            job_id = str(row["id"])
            for dep in depends_on:
                c.execute(insert(t.job_dependencies).values(job_id=job_id, depends_on_id=dep))
            c.execute(text("SELECT pg_notify('jobs_new', :id)"), {"id": job_id})
            return _job(row, tuple(depends_on))

    def find_active(self, dedupe_key: str) -> JobRecord | None:
        with self._tx() as c:
            row = (
                c.execute(
                    select(t.jobs).where(
                        and_(t.jobs.c.dedupe_key == dedupe_key, t.jobs.c.status.in_(("queued", "running")))
                    )
                )
                .mappings()
                .first()
            )
            return _job(row, self._deps(c, str(row["id"]))) if row else None

    def claim(self, worker_id: str, only_children_of: str | None = None) -> JobRecord | None:
        with self._tx() as c:
            row = (
                c.execute(CLAIM_SQL, {"worker_id": worker_id, "only_children_of": only_children_of})
                .mappings()
                .first()
            )
            return _job(row, self._deps(c, str(row["id"]))) if row else None

    def heartbeat(self, job_id: str, worker_id: str) -> bool:
        with self._tx() as c:
            return bool(
                c.execute(
                    update(t.jobs)
                    .where(
                        and_(
                            t.jobs.c.id == job_id,
                            t.jobs.c.worker_id == worker_id,
                            t.jobs.c.status.in_(("running", "cancel_requested")),
                        )
                    )
                    .values(heartbeat_at=func.now())
                ).rowcount
            )

    def complete(
        self,
        job_id: str,
        worker_id: str,
        status: Literal["succeeded", "failed", "cancelled", "deduplicated"],
        *,
        result_ref: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
    ) -> None:
        with self._tx() as c:
            job = c.execute(select(t.jobs).where(t.jobs.c.id == job_id).with_for_update()).mappings().first()
            if job is None:
                raise NotFound(f"job {job_id}")
            if job["worker_id"] != worker_id:
                raise Conflict(f"job {job_id} is not owned by {worker_id}")
            if (
                status == "failed"
                and job["attempts"] < job["max_attempts"]
                and not (error or {}).get("permanent")
            ):
                backoff = timedelta(seconds=min(300, 15 * 2 ** job["attempts"]))
                c.execute(
                    update(t.jobs)
                    .where(t.jobs.c.id == job_id)
                    .values(
                        status="queued", worker_id=None, error=error, run_after=datetime.now(UTC) + backoff
                    )
                )
                c.execute(text("SELECT pg_notify('jobs_new', :id)"), {"id": job_id})
                return
            c.execute(
                update(t.jobs)
                .where(t.jobs.c.id == job_id)
                .values(status=status, result_ref=result_ref, error=error, finished_at=func.now())
            )
            if status == "failed":
                self._fail_dependents(c, job_id)
            c.execute(text("SELECT pg_notify('jobs_new', :id)"), {"id": job_id})

    def _fail_dependents(self, c: Connection, job_id: str) -> None:
        rows = c.execute(
            text(
                """
            WITH RECURSIVE dependents(id) AS (
              SELECT d.job_id FROM job_dependencies d JOIN jobs j ON j.id = d.job_id
              WHERE d.depends_on_id = CAST(:id AS uuid) AND j.type <> 'system'
              UNION
              SELECT d.job_id FROM job_dependencies d JOIN dependents p ON d.depends_on_id = p.id
              JOIN jobs j ON j.id = d.job_id WHERE j.type <> 'system')
            UPDATE jobs SET status = 'failed', finished_at = now(),
                error = jsonb_build_object('reason', 'dependency_failed', 'dependency', CAST(:id AS text))
            WHERE id IN (SELECT id FROM dependents) AND status = 'queued'
            RETURNING id
            """
            ),
            {"id": job_id},
        )
        rows.close()

    def release(self, job_id: str, worker_id: str) -> None:
        with self._tx() as c:
            c.execute(
                update(t.jobs)
                .where(
                    and_(
                        t.jobs.c.id == job_id,
                        t.jobs.c.worker_id == worker_id,
                        t.jobs.c.status.in_(("running", "cancel_requested")),
                    )
                )
                .values(status="queued", worker_id=None, attempts=func.greatest(t.jobs.c.attempts - 1, 0))
            )
            c.execute(text("SELECT pg_notify('jobs_new', :id)"), {"id": job_id})

    def reap(self, stale_after_s: int) -> Sequence[str]:
        with self._tx() as c:
            stale = (
                c.execute(
                    text(
                        """SELECT id, attempts, max_attempts FROM jobs
                   WHERE status = 'running' AND heartbeat_at < now() - make_interval(secs => :s)
                   FOR UPDATE SKIP LOCKED"""
                    ),
                    {"s": stale_after_s},
                )
                .mappings()
                .all()
            )
            reaped = []
            for row in stale:
                job_id = str(row["id"])
                if row["attempts"] < row["max_attempts"]:
                    c.execute(
                        update(t.jobs).where(t.jobs.c.id == job_id).values(status="queued", worker_id=None)
                    )
                else:
                    c.execute(
                        update(t.jobs)
                        .where(t.jobs.c.id == job_id)
                        .values(status="failed", finished_at=func.now(), error={"reason": "heartbeat_lost"})
                    )
                    self._fail_dependents(c, job_id)
                reaped.append(job_id)
            if reaped:
                c.execute(text("SELECT pg_notify('jobs_new', 'reaped')"))
            return reaped

    def request_cancel(self, job_id: str) -> JobRecord:
        with self._tx() as c:
            row = (
                c.execute(
                    update(t.jobs)
                    .where(t.jobs.c.id == job_id)
                    .values(
                        status=text(
                            "CASE WHEN status = 'queued' THEN 'cancelled' WHEN status = 'running' THEN 'cancel_requested' "
                            "ELSE status END"
                        ),
                        finished_at=text("CASE WHEN status = 'queued' THEN now() ELSE finished_at END"),
                    )
                    .returning(t.jobs)
                )
                .mappings()
                .first()
            )
            if row is None:
                raise NotFound(f"job {job_id}")
            return _job(row, self._deps(c, job_id))

    def is_cancel_requested(self, job_id: str) -> bool:
        with self._tx() as c:
            return (
                c.execute(select(t.jobs.c.status).where(t.jobs.c.id == job_id)).scalar() == "cancel_requested"
            )

    def get(self, job_id: str) -> JobRecord:
        with self._tx() as c:
            row = c.execute(select(t.jobs).where(t.jobs.c.id == job_id)).mappings().first()
            if row is None:
                raise NotFound(f"job {job_id}")
            return _job(row, self._deps(c, job_id))

    def children(self, parent_id: str) -> Sequence[JobRecord]:
        with self._tx() as c:
            rows = c.execute(
                select(t.jobs)
                .where(t.jobs.c.parent_id == parent_id)
                .order_by(t.jobs.c.created_at, t.jobs.c.id)
            ).mappings()
            return [_job(r) for r in rows]

    def dependencies(self, job_id: str) -> Sequence[JobRecord]:
        with self._tx() as c:
            rows = c.execute(
                select(t.jobs)
                .join(t.job_dependencies, t.job_dependencies.c.depends_on_id == t.jobs.c.id)
                .where(t.job_dependencies.c.job_id == job_id)
                .order_by(t.jobs.c.id)
            ).mappings()
            return [_job(r) for r in rows]

    def wait_for_new(self, timeout_s: float) -> None:
        """``LISTEN jobs_new`` on a dedicated autocommit connection; returns on notification or timeout."""
        with self._listen_lock:
            try:
                if self._listener is None or self._listener.closed:
                    self._listener = psycopg.connect(self._dsn, autocommit=True)
                    self._listener.execute("LISTEN jobs_new")
                for _ in self._listener.notifies(timeout=timeout_s, stop_after=1):
                    break
            except psycopg.Error:
                self._close_listener()
                time.sleep(min(timeout_s, 1.0))

    def _close_listener(self) -> None:
        listener, self._listener = self._listener, None
        if listener is not None and not listener.closed:
            with contextlib.suppress(psycopg.Error):
                listener.close()

    def close(self) -> None:
        """Close the dedicated LISTEN connection (worker shutdown, tests)."""
        with self._listen_lock:
            self._close_listener()


class PgStepRuns(PgBase):
    def record(self, run: StepRunRecord) -> None:
        with self._tx() as c:
            c.execute(insert(t.step_runs).values(**run.__dict__))

    def list_for_analysis(self, analysis_id: str) -> Sequence[StepRunRecord]:
        with self._tx() as c:
            rows = c.execute(
                select(t.step_runs).where(t.step_runs.c.analysis_id == analysis_id).order_by(t.step_runs.c.id)
            ).mappings()
            return [StepRunRecord(**{k: v for k, v in _row_dict(r).items() if k != "id"}) for r in rows]


class PgStepCache(PgBase):
    def get(self, cache_key: str) -> dict[str, str] | None:
        with self._tx() as c:
            row = c.execute(
                update(t.step_cache)
                .where(t.step_cache.c.cache_key == cache_key)
                .values(last_used_at=func.now())
                .returning(t.step_cache.c.output_refs)
            ).first()
            return dict(row[0]) if row else None

    def put(self, cache_key: str, step_id: str, step_version: str, outputs: dict[str, str]) -> None:
        stmt = pg_insert(t.step_cache).values(
            cache_key=cache_key, step_id=step_id, step_version=step_version, output_refs=outputs
        )
        with self._tx() as c:
            c.execute(
                stmt.on_conflict_do_update(
                    index_elements=["cache_key"], set_={"output_refs": outputs, "last_used_at": func.now()}
                )
            )

    def record_blob(self, key: str, plugin_id: str, content_hash: str) -> None:
        stmt = pg_insert(t.blob_cache).values(key=key, plugin_id=plugin_id, content_hash=content_hash)
        with self._tx() as c:
            c.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={"last_used_at": func.now()}))


class PgArtifactIndex(PgBase):
    def put(self, record: ArtifactRecord) -> None:
        stmt = pg_insert(t.artifacts).values(**record.__dict__)
        with self._tx() as c:
            c.execute(
                stmt.on_conflict_do_update(
                    constraint="uq_artifacts_analysis_snapshot_key",
                    set_={
                        "content_hash": record.content_hash,
                        "path": record.path,
                        "size_bytes": record.size_bytes,
                        "media_type": record.media_type,
                    },
                )
            )

    def get(self, analysis_id: str, snapshot_sha: str | None, key: str) -> ArtifactRecord | None:
        snap = (
            t.artifacts.c.snapshot_sha.is_(None)
            if snapshot_sha is None
            else t.artifacts.c.snapshot_sha == snapshot_sha
        )
        with self._tx() as c:
            row = (
                c.execute(
                    select(t.artifacts).where(
                        and_(t.artifacts.c.analysis_id == analysis_id, snap, t.artifacts.c.key == key)
                    )
                )
                .mappings()
                .first()
            )
        return ArtifactRecord(**{k: v for k, v in _row_dict(row).items() if k != "id"}) if row else None

    def list_for_analysis(
        self, analysis_id: str, snapshot_sha: str | None = None
    ) -> Sequence[ArtifactRecord]:
        query = select(t.artifacts).where(t.artifacts.c.analysis_id == analysis_id)
        if snapshot_sha is not None:
            query = query.where(t.artifacts.c.snapshot_sha == snapshot_sha)
        with self._tx() as c:
            rows = c.execute(
                query.order_by(t.artifacts.c.snapshot_sha.nullsfirst(), t.artifacts.c.key)
            ).mappings()
            return [ArtifactRecord(**{k: v for k, v in _row_dict(r).items() if k != "id"}) for r in rows]

    def delete_for_analysis(self, analysis_id: str) -> None:
        with self._tx() as c:
            c.execute(delete(t.artifacts).where(t.artifacts.c.analysis_id == analysis_id))


class PgFindings(PgBase):
    def replace(self, analysis_id: str, ranked: Sequence[tuple[int, Finding]]) -> None:
        with self._tx() as c:
            c.execute(delete(t.findings).where(t.findings.c.analysis_id == analysis_id))
            if not ranked:
                return
            c.execute(
                insert(t.findings),
                [
                    {
                        "analysis_id": analysis_id,
                        "fingerprint": f.fingerprint,
                        "rank": rank,
                        "rule_id": f.rule_id,
                        "module_id": f.module_id,
                        "dimension": f.dimension.value,
                        "category": f.category,
                        "severity": f.severity.value,
                        "confidence": f.confidence,
                        "is_candidate": f.is_candidate,
                        "title": f.title,
                        "summary": f.summary,
                        "entity_id": f.entity_ids[0] if f.entity_ids else None,
                        "entity_ids": list(f.entity_ids),
                        "repos": sorted({s.repo for s in f.all_spans}),
                        "verdict": f.judgement.verdict if f.judgement else None,
                        "primary_span": f.primary_span.model_dump(mode="json") if f.primary_span else None,
                        "priority": f.priority,
                        "impact": [i.model_dump(mode="json") for i in f.impact],
                        "effort": f.effort.value if f.effort else None,
                        "data": f.model_dump(mode="json"),
                    }
                    for rank, f in ranked
                ],
            )

    def query(self, analysis_id: str, flt: FindingFilter, cursor: str | None, limit: int) -> FindingPage:
        f = t.findings.c
        conditions = [f.analysis_id == analysis_id]
        if flt.dimension:
            conditions.append(f.dimension == flt.dimension)
        if flt.severity:
            conditions.append(f.severity == flt.severity)
        if flt.rule:
            conditions.append(f.rule_id == flt.rule)
        if flt.module:
            conditions.append(f.entity_ids.any(flt.module))
        if flt.candidate is not None:
            conditions.append(f.is_candidate.is_(flt.candidate))
        if flt.verdict:
            conditions.append(f.verdict == flt.verdict)
        if flt.repo:
            conditions.append(f.repos.any(flt.repo))
        if flt.q:
            pattern = f"%{flt.q}%"
            conditions.append(or_(f.title.ilike(pattern), f.summary.ilike(pattern), f.rule_id.ilike(pattern)))
        with self._tx() as c:
            total = c.execute(
                select(func.count()).select_from(t.findings).where(and_(*conditions))
            ).scalar_one()
            page_conditions = list(conditions)
            if cursor:
                rank, fingerprint = decode_cursor(cursor)
                page_conditions.append(or_(f.rank > rank, and_(f.rank == rank, f.fingerprint > fingerprint)))
            rows = c.execute(
                select(f.rank, f.data)
                .where(and_(*page_conditions))
                .order_by(f.rank, f.fingerprint)
                .limit(limit + 1)
            ).all()
        items = [(int(r[0]), Finding.model_validate(r[1])) for r in rows[:limit]]
        next_cursor = encode_cursor(items[-1][0], items[-1][1].fingerprint) if len(rows) > limit else None
        return FindingPage(items=tuple(items), next_cursor=next_cursor, total=int(total))

    def get(self, analysis_id: str, fingerprint: str) -> tuple[int, Finding] | None:
        with self._tx() as c:
            row = c.execute(
                select(t.findings.c.rank, t.findings.c.data).where(
                    and_(t.findings.c.analysis_id == analysis_id, t.findings.c.fingerprint == fingerprint)
                )
            ).first()
        return (int(row[0]), Finding.model_validate(row[1])) if row else None


class PgMeasures(PgBase):
    def replace(self, analysis_id: str, measures: Sequence[tuple[int, Measure]]) -> None:
        with self._tx() as c:
            c.execute(delete(t.measures).where(t.measures.c.analysis_id == analysis_id))
            if measures:
                c.execute(
                    insert(t.measures),
                    [
                        {
                            "analysis_id": analysis_id,
                            "measure_id": m.id,
                            "type": m.type.value,
                            "rank": rank,
                            "finding_fingerprints": list(m.finding_fingerprints),
                            "expected_impact": [i.model_dump(mode="json") for i in m.expected_impact],
                            "effort": m.effort.value,
                            "data": m.model_dump(mode="json"),
                        }
                        for rank, m in measures
                    ],
                )

    def list_for_analysis(self, analysis_id: str) -> Sequence[tuple[int, Measure]]:
        with self._tx() as c:
            rows = c.execute(
                select(t.measures.c.rank, t.measures.c.data)
                .where(t.measures.c.analysis_id == analysis_id)
                .order_by(t.measures.c.rank)
            ).all()
        return [(int(r[0]), Measure.model_validate(r[1])) for r in rows]


class PgSnippets(PgBase):
    def put_many(self, analysis_id: str, snippets: Sequence[Snippet]) -> None:
        if not snippets:
            return
        stmt = pg_insert(t.snippets).values(
            [
                {
                    "analysis_id": analysis_id,
                    "repo_key": s.repo,
                    "path": s.path,
                    "start_line": s.start_line,
                    "end_line": s.end_line,
                    "commit_sha": s.commit_sha,
                    "language": s.language,
                    "content": s.content,
                }
                for s in snippets
            ]
        )
        with self._tx() as c:
            c.execute(stmt.on_conflict_do_nothing(constraint="uq_snippets_location"))

    def find(self, analysis_id: str, repo: str, path: str, start: int, end: int) -> Snippet | None:
        s = t.snippets.c
        with self._tx() as c:
            row = (
                c.execute(
                    select(t.snippets)
                    .where(
                        and_(
                            s.analysis_id == analysis_id,
                            s.repo_key == repo,
                            s.path == path,
                            s.start_line <= start,
                            s.end_line >= end,
                        )
                    )
                    .order_by(s.end_line - s.start_line)
                    .limit(1)
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return Snippet(
            repo=row["repo_key"],
            path=row["path"],
            start_line=row["start_line"],
            end_line=row["end_line"],
            commit_sha=row["commit_sha"],
            language=row["language"],
            content=row["content"],
        )


class PgComparisons(PgBase):
    def create(
        self,
        *,
        project_id: str,
        base_analysis_id: str,
        head_analysis_id: str,
        config_hash: str,
        preset: str | None,
    ) -> ComparisonRecord:
        with self._tx() as c:
            row = (
                c.execute(
                    insert(t.comparisons)
                    .values(
                        project_id=project_id,
                        base_analysis_id=base_analysis_id,
                        head_analysis_id=head_analysis_id,
                        config_hash=config_hash,
                        preset=preset,
                    )
                    .returning(t.comparisons)
                )
                .mappings()
                .one()
            )
        return self._record(row)

    @staticmethod
    def _record(row: RowMapping) -> ComparisonRecord:
        r = _row_dict(row)
        return ComparisonRecord(
            str(r["id"]),
            r["project_id"],
            r["base_analysis_id"],
            r["head_analysis_id"],
            r["config_hash"],
            r["status"],
            r["verdict"],
            r["data"],
            r["created_at"],
            r["finished_at"],
            r["preset"],
        )

    def get(self, comparison_id: str) -> ComparisonRecord:
        with self._tx() as c:
            row = (
                c.execute(select(t.comparisons).where(t.comparisons.c.id == comparison_id)).mappings().first()
            )
        if row is None:
            raise NotFound(f"comparison {comparison_id}")
        return self._record(row)

    def find(self, base_analysis_id: str, head_analysis_id: str, config_hash: str) -> ComparisonRecord | None:
        cc = t.comparisons.c
        with self._tx() as c:
            row = (
                c.execute(
                    select(t.comparisons).where(
                        and_(
                            cc.base_analysis_id == base_analysis_id,
                            cc.head_analysis_id == head_analysis_id,
                            cc.config_hash == config_hash,
                        )
                    )
                )
                .mappings()
                .first()
            )
        return self._record(row) if row else None

    def set_result(
        self, comparison_id: str, status: str, verdict: str | None, data: dict[str, Any] | None
    ) -> None:
        values: dict[str, Any] = {"status": status, "verdict": verdict, "data": data}
        if status in ("succeeded", "failed"):
            values["finished_at"] = func.now()
        with self._tx() as c:
            c.execute(update(t.comparisons).where(t.comparisons.c.id == comparison_id).values(**values))


class PgExports(PgBase):
    @staticmethod
    def _record(row: RowMapping) -> ExportRecord:
        r = _row_dict(row)
        return ExportRecord(
            str(r["id"]),
            r["analysis_id"],
            r["comparison_id"],
            r["type"],
            r["status"],
            r["path"],
            r["created_at"],
            r["job_id"],
        )

    def create(
        self, *, analysis_id: str | None, comparison_id: str | None, export_type: str, job_id: str | None
    ) -> ExportRecord:
        with self._tx() as c:
            row = (
                c.execute(
                    insert(t.exports)
                    .values(
                        analysis_id=analysis_id, comparison_id=comparison_id, type=export_type, job_id=job_id
                    )
                    .returning(t.exports)
                )
                .mappings()
                .one()
            )
        return self._record(row)

    def get(self, export_id: str) -> ExportRecord:
        with self._tx() as c:
            row = c.execute(select(t.exports).where(t.exports.c.id == export_id)).mappings().first()
        if row is None:
            raise NotFound(f"export {export_id}")
        return self._record(row)

    def set_result(self, export_id: str, status: str, path: str | None) -> None:
        with self._tx() as c:
            c.execute(update(t.exports).where(t.exports.c.id == export_id).values(status=status, path=path))


class PgLlmCalls(PgBase):
    @staticmethod
    def _record(row: RowMapping) -> LlmCallRecord:
        r = _row_dict(row)
        r["id"] = str(r["id"])
        r["cost_eur"] = float(r["cost_eur"])
        return LlmCallRecord(**r)

    def record(self, call: LlmCallRecord) -> None:
        with self._tx() as c:
            c.execute(insert(t.llm_calls).values(**call.__dict__))

    def find_valid(self, prompt_hash: str) -> LlmCallRecord | None:
        with self._tx() as c:
            row = (
                c.execute(
                    select(t.llm_calls)
                    .where(and_(t.llm_calls.c.prompt_hash == prompt_hash, t.llm_calls.c.valid.is_(True)))
                    .order_by(t.llm_calls.c.created_at.desc())
                    .limit(1)
                )
                .mappings()
                .first()
            )
        return self._record(row) if row else None

    def cost_since(self, since: datetime) -> float:
        with self._tx() as c:
            value: object = c.execute(
                select(func.coalesce(func.sum(t.llm_calls.c.cost_eur), 0)).where(
                    t.llm_calls.c.created_at >= since
                )
            ).scalar_one()
        return float(str(value))

    def recent(self, *, analysis_id: str | None = None, limit: int = 200) -> Sequence[LlmCallRecord]:
        query = select(t.llm_calls).order_by(t.llm_calls.c.created_at.desc()).limit(limit)
        if analysis_id is not None:
            query = query.where(t.llm_calls.c.analysis_id == analysis_id)
        with self._tx() as c:
            return [self._record(r) for r in c.execute(query).mappings()]


class PgDataSnapshots(PgBase):
    def put(self, record: DataSnapshotRecord) -> None:
        with self._tx() as c:
            c.execute(insert(t.data_snapshots).values(**record.__dict__))

    def get(self, snapshot_id: str) -> DataSnapshotRecord:
        with self._tx() as c:
            row = (
                c.execute(select(t.data_snapshots).where(t.data_snapshots.c.id == snapshot_id))
                .mappings()
                .first()
            )
        if row is None:
            raise NotFound(f"data snapshot {snapshot_id}")
        r = _row_dict(row)
        r["id"] = str(r["id"])
        return DataSnapshotRecord(**r)


class PgNotifier:
    """``NOTIFY progress`` (Abschnitt 10): payloads stay small (< 8000 bytes)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def notify(self, channel: str, payload: dict[str, Any]) -> None:
        text_payload = json.dumps(payload, separators=(",", ":"), default=str)
        if len(text_payload) > 7500:
            text_payload = json.dumps({k: payload[k] for k in ("analysis_id", "event") if k in payload})
        with self._engine.begin() as c:
            c.execute(
                text("SELECT pg_notify(:channel, :payload)"), {"channel": channel, "payload": text_payload}
            )


class PgAdvisoryLocks:
    """``pg_advisory_lock(hashtext(key))`` around mirror fetch/update (Abschnitt 12.8)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @contextmanager
    def __call__(self, key: str) -> Iterator[None]:
        with self._engine.connect() as c:
            c.execute(text("SELECT pg_advisory_lock(hashtext(:k))"), {"k": key})
            try:
                yield
            finally:
                c.execute(text("SELECT pg_advisory_unlock(hashtext(:k))"), {"k": key})
                c.commit()


def postgres_metadata(engine: Engine, dsn: str) -> tuple[Metadata, PgStepCache]:
    step_cache = PgStepCache(engine)
    return (
        Metadata(
            projects=PgProjects(engine),
            analyses=PgAnalyses(engine),
            jobs=PgJobs(engine, dsn),
            step_runs=PgStepRuns(engine),
            step_cache=step_cache,
            artifacts=PgArtifactIndex(engine),
            findings=PgFindings(engine),
            measures=PgMeasures(engine),
            snippets=PgSnippets(engine),
            comparisons=PgComparisons(engine),
            exports=PgExports(engine),
            llm_calls=PgLlmCalls(engine),
            data_snapshots=PgDataSnapshots(engine),
        ),
        step_cache,
    )
