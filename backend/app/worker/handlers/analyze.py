"""Handler ``analyze`` (Abschnitt 3.5, 12.5): mirror → resolve SHA → dedupe → pipeline → persist.
The workspace is ALWAYS deleted afterwards (Abschnitt 2.6)."""

import time

from app.domain.models.timeline import SnapshotRef
from app.pipeline.context import AnalysisRef
from app.pipeline.runner import Cancelled, DeadlineExceeded, PipelineRunner, RunnerDeps, StepFailed
from app.ports.git import GitError
from app.ports.metadata import JobRecord
from app.worker.context import HandlerEnv, HandlerResult, JobCancelled, PermanentJobError, ShutdownRequested
from app.worker.handlers.common import enabled_steps, event
from app.worker.persist import persist_outcome
from app.worker.prefetch import FanoutPrefetch


def handle(job: JobRecord, env: HandlerEnv) -> HandlerResult:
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
        plan = backend.registry.plan("repo", enabled_steps(backend.config))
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
                locale=backend.settings.report_locale,
            ),
        )
        started = time.monotonic()
        outcome = runner.run()
        summary = persist_outcome(backend, analysis_id, sha, outcome, data, plan.missing)
        meta.analyses.set_status(analysis_id, "succeeded")
        log.info(
            "analysis_succeeded", duration_s=round(time.monotonic() - started, 1), grade=summary.get("grade")
        )
        backend.progress.emit(event(analysis_id, "done", {"summary": summary}))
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
        backend.progress.emit(event(analysis_id, "failed", error))
        raise PermanentJobError(str(exc), "step_failed", error) from exc
    except DeadlineExceeded as exc:
        meta.analyses.set_status(analysis_id, "failed", {"reason": "timeout"})
        raise PermanentJobError(str(exc), "timeout") from exc
    finally:
        workspace.cleanup()
        if backend.settings.ephemeral_mode:
            backend.mirrors.remove(source)
