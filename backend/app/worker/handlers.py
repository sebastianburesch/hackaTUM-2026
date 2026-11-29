"""Job handlers per job type (Abschnitt 12.8): ``analyze`` (mirror → resolve SHA → dedupe → pipeline → persist),
``system`` (stages 3–7 over the merged facts of a project's repo analyses, BE-27), ``parse_blobs`` and
``refresh_check`` (Abschnitt 3.4), and the ``export_*`` handlers (``app.worker.exports``)."""

import time

from app.contracts.steps import STEP_SPECS
from app.domain.models.timeline import SnapshotRef
from app.pipeline.artifacts import StoredAnalysisReader
from app.pipeline.config import PipelineConfig
from app.pipeline.context import AnalysisRef
from app.pipeline.runner import Cancelled, DeadlineExceeded, PipelineRunner, RunnerDeps, StepFailed
from app.ports.git import GitError
from app.ports.metadata import AnalysisRecord, AnalysisRepository, JobRecord, SystemPart
from app.ports.services import ProgressEvent
from app.services.analyses import system_key
from app.services.reads import head_snapshot_of
from app.worker import exports
from app.worker.context import (
    HandlerEnv,
    HandlerResult,
    JobCancelled,
    JobHandler,
    PermanentJobError,
    ShutdownRequested,
)
from app.worker.persist import persist_outcome
from app.worker.prefetch import FanoutPrefetch, run_parse_blobs


def _enabled_steps(config: PipelineConfig) -> dict[str, bool]:
    return {spec.id: config.step_enabled(spec.id, spec.enabled_by_default) for spec in STEP_SPECS}


# --- analyze: the workspace is ALWAYS deleted afterwards (Abschnitt 2.6) ---------------------------------------


def handle_analyze(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    backend = env.backend
    meta = backend.metadata
    analysis_id = str(job.payload["analysis_id"])
    analysis = meta.analyses.get(analysis_id)
    repo = meta.projects.repository_by_id(str(job.payload["repository_id"]))
    log = env.log.bind(analysis_id=analysis_id, repo=repo.key)
    meta.analyses.set_status(analysis_id, "running")

    local_path = job.payload.get("local_path")
    try:
        source = backend.mirror_source(repo, str(local_path) if local_path else None)
    except PermissionError as exc:
        raise PermanentJobError(str(exc), "local_source_forbidden") from exc
    try:
        mirror = backend.mirrors.ensure(source)
    except GitError as exc:
        meta.analyses.set_status(analysis_id, "failed", {"reason": "fetch_failed", "message": str(exc)[:500]})
        raise
    git = backend.git(mirror)
    try:
        requested = job.payload.get("sha") or job.payload.get("ref") or "HEAD"
        sha = git.resolve(str(requested))
    except GitError as exc:
        meta.analyses.set_status(analysis_id, "failed", {"reason": "unknown_ref", "message": str(exc)[:500]})
        raise PermanentJobError(str(exc), "unknown_ref") from exc
    commit = git.commit_meta(sha)
    ref = job.payload.get("ref")
    meta.analyses.set_commit(analysis_id, sha, commit.committer_date, str(ref) if ref else None)

    existing = meta.analyses.find_succeeded(repo.id, sha, analysis.config_hash)
    if existing is not None and existing.id != analysis_id:
        meta.analyses.set_status(
            analysis_id, "cancelled", {"reason": "deduplicated", "analysis_id": existing.id}
        )
        log.info("analysis_deduplicated", existing=existing.id)
        return HandlerResult("deduplicated", {"analysis_id": existing.id})

    workspace = backend.workspace(job.id, mirror)
    data = backend.data_port()
    try:
        plan = backend.registry.plan("repo", _enabled_steps(backend.config))
        head = SnapshotRef(sha=sha, date=commit.committer_date, is_head=True, markers=("head",))
        runner = PipelineRunner(
            plan=plan,
            config=backend.config,
            analysis=AnalysisRef(
                id=analysis_id,
                kind="repo",
                project_id=analysis.project_id,
                repo_key="",
                head_sha=sha,
                config_hash=analysis.config_hash,
                repository_id=repo.id,
                repo_url=repo.repo_url,
            ),
            head=head,
            deps=RunnerDeps(
                store=backend.store,
                artifact_index=meta.artifacts,
                step_runs=meta.step_runs,
                step_cache=meta.step_cache,
                tools=backend.tools,
                git=git,
                llm=backend.llm,
                data=data,
                links=backend.links({"": repo}),
                blobs=backend.blobs,
                languages=backend.languages,
                rules=backend.rules,
                non_production=backend.non_production,
                progress=backend.progress,
                worktrees=workspace,
                log=log,
                cancel_requested=env.cancel_check(job.id),
                prefetch=FanoutPrefetch(backend, env, job.id, mirror),
                deadline_monotonic=env.deadline_monotonic,
            ),
        )
        started = time.monotonic()
        outcome = runner.run()
        summary = persist_outcome(backend, analysis_id, sha, outcome, data)
        meta.analyses.set_status(analysis_id, "succeeded")
        log.info(
            "analysis_succeeded", duration_s=round(time.monotonic() - started, 1), grade=summary.get("grade")
        )
        backend.progress.emit(ProgressEvent(analysis_id, "done", {"summary": summary}))
        return HandlerResult("succeeded", {"analysis_id": analysis_id})
    except Cancelled as exc:
        if env.shutdown.is_set():
            meta.analyses.set_status(analysis_id, "queued")
            raise ShutdownRequested(str(exc)) from exc
        meta.analyses.set_status(analysis_id, "cancelled", {"reason": "cancelled"})
        raise JobCancelled(str(exc)) from exc
    except StepFailed as exc:
        error = {"reason": "step_failed", "step": exc.step_id, "message": exc.detail[:1000]}
        meta.analyses.set_status(analysis_id, "failed", error)
        backend.progress.emit(ProgressEvent(analysis_id, "failed", dict(error)))
        raise PermanentJobError(str(exc), "step_failed", error) from exc
    except DeadlineExceeded as exc:
        meta.analyses.set_status(analysis_id, "failed", {"reason": "timeout"})
        raise PermanentJobError(str(exc), "timeout") from exc
    finally:
        workspace.cleanup()
        if backend.settings.ephemeral_mode:
            backend.mirrors.remove(source)


# --- system: runs when all dependencies are terminal and at least two repos succeeded; the missing repos are
# recorded in the coverage. The merge itself is the BE-27 step ``system.merge``. -----------------------------

MIN_REPOS = 2


def _resolve_part(analyses: AnalysisRepository, analysis_id: str) -> AnalysisRecord | None:
    record = analyses.get(analysis_id)
    error = record.error or {}
    if record.status == "cancelled" and error.get("reason") == "deduplicated":
        record = analyses.get(str(error["analysis_id"]))
    return record if record.status == "succeeded" else None


def handle_system(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    backend = env.backend
    meta = backend.metadata
    analysis_id = str(job.payload["analysis_id"])
    project_id = str(job.payload["project_id"])
    raw_parts = job.payload.get("parts") or {}
    assert isinstance(raw_parts, dict)
    meta.analyses.set_status(analysis_id, "running")

    succeeded: dict[str, AnalysisRecord] = {}
    missing: list[str] = []
    for key in sorted(raw_parts):
        record = _resolve_part(meta.analyses, str(raw_parts[key]))
        if record is None or record.commit_sha is None:
            missing.append(key)
        else:
            succeeded[key] = record
    if len(succeeded) < MIN_REPOS:
        error = {"reason": "too_few_repos", "missing": missing}
        meta.analyses.set_status(analysis_id, "failed", error)
        raise PermanentJobError(
            "a system analysis needs at least two successful repo analyses", "too_few_repos", error
        )

    parts = tuple(SystemPart(k, a.id, a.commit_sha or "") for k, a in sorted(succeeded.items()))
    key = system_key([(p.repository_key, p.commit_sha) for p in parts])
    analysis = meta.analyses.get(analysis_id)
    meta.analyses.set_system(analysis_id, parts, key)
    existing = meta.analyses.find_succeeded_system(project_id, key, analysis.config_hash)
    if existing is not None and existing.id != analysis_id:
        meta.analyses.set_status(
            analysis_id, "cancelled", {"reason": "deduplicated", "analysis_id": existing.id}
        )
        return HandlerResult("deduplicated", {"analysis_id": existing.id})

    newest = max(succeeded.values(), key=lambda a: (a.commit_date, a.commit_sha))
    assert newest.commit_sha is not None
    assert newest.commit_date is not None
    head = SnapshotRef(sha=newest.commit_sha, date=newest.commit_date, is_head=True, markers=("head",))
    repos = {k: meta.projects.repository_by_id(a.repository_id or "") for k, a in succeeded.items()}
    readers = {
        k: StoredAnalysisReader(meta.artifacts, backend.store, a.id, head_snapshot_of(a))
        for k, a in succeeded.items()
    }
    data = backend.data_port()
    log = env.log.bind(analysis_id=analysis_id, kind="system")
    plan = backend.registry.plan("system", _enabled_steps(backend.config))
    runner = PipelineRunner(
        plan=plan,
        config=backend.config,
        analysis=AnalysisRef(
            id=analysis_id,
            kind="system",
            project_id=project_id,
            repo_key="",
            head_sha=key,
            config_hash=analysis.config_hash,
            system_parts=tuple((p.repository_key, p.analysis_id, p.commit_sha) for p in parts),
        ),
        head=head,
        deps=RunnerDeps(
            store=backend.store,
            artifact_index=meta.artifacts,
            step_runs=meta.step_runs,
            step_cache=meta.step_cache,
            tools=backend.tools,
            git=None,
            llm=backend.llm,
            data=data,
            links=backend.links(repos),
            blobs=backend.blobs,
            languages=backend.languages,
            rules=backend.rules,
            non_production=backend.non_production,
            progress=backend.progress,
            worktrees=None,
            log=log,
            cancel_requested=env.cancel_check(job.id),
            deadline_monotonic=env.deadline_monotonic,
            system_inputs=readers,
        ),
    )
    try:
        outcome = runner.run()
    except Cancelled as exc:
        if env.shutdown.is_set():
            meta.analyses.set_status(analysis_id, "queued")
            raise ShutdownRequested(str(exc)) from exc
        meta.analyses.set_status(analysis_id, "cancelled", {"reason": "cancelled"})
        raise JobCancelled(str(exc)) from exc
    except StepFailed as exc:
        error = {"reason": "step_failed", "step": exc.step_id, "message": exc.detail[:1000]}
        meta.analyses.set_status(analysis_id, "failed", error)
        raise PermanentJobError(str(exc), "step_failed", error) from exc
    summary = persist_outcome(backend, analysis_id, head.sha, outcome, data)
    if missing:
        current = meta.analyses.get(analysis_id)
        coverage = dict(current.coverage or {})
        coverage["missing_repos"] = missing
        meta.analyses.set_result(
            analysis_id,
            summary=summary,
            coverage=coverage,
            tool_versions=outcome.tool_versions,
            data_snapshots=current.data_snapshots or [],
        )
    meta.analyses.set_status(analysis_id, "succeeded")
    backend.progress.emit(ProgressEvent(analysis_id, "done", {"summary": summary}))
    return HandlerResult("succeeded", {"analysis_id": analysis_id})


# --- maintenance ----------------------------------------------------------------------------------------------


def handle_parse_blobs(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    parsed, failed = run_parse_blobs(env.backend, job.payload)
    return HandlerResult("succeeded", {"parsed": parsed, "failed": failed})


def handle_refresh_check(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    """Optional: enqueue ``analyze`` for repos whose remote HEAD moved (Abschnitt 3.4)."""
    backend = env.backend
    meta = backend.metadata
    project_id = str(job.payload["project_id"])
    queued: list[str] = []
    for repo in meta.projects.repositories(project_id):
        mirror = backend.mirrors.ensure(backend.mirror_source(repo))
        head = backend.git(mirror).resolve("HEAD")
        latest = meta.analyses.latest_succeeded(project_id, repo.id)
        if latest is None or latest.commit_sha != head:
            result = backend.service.request_analyses(project_id, repo_key=repo.key, sha=head)
            queued.extend(result.job_ids)
    return HandlerResult("succeeded", {"queued": queued})


HANDLERS: dict[str, JobHandler] = {
    "analyze": handle_analyze,
    "parse_blobs": handle_parse_blobs,
    "system": handle_system,
    "refresh_check": handle_refresh_check,
    "export_pptx": exports.handle_pptx,
    "export_sarif": exports.handle_sarif,
    "export_report": exports.handle_report,
}
