"""Handler ``system`` (Abschnitt 3.3, 12.5, BE-27): stages 3–7 over the merged facts of the latest successful
repo analyses of a project. Runs when all dependencies are terminal and at least two repos succeeded; the
missing repos are recorded in the coverage. The merge itself is the BE-27 step ``system.merge``."""

from app.domain.models.timeline import SnapshotRef
from app.pipeline.artifacts import StoredAnalysisReader
from app.pipeline.context import AnalysisRef
from app.pipeline.runner import Cancelled, PipelineRunner, RunnerDeps, StepFailed
from app.ports.metadata import AnalysisRecord, AnalysisRepository, JobRecord, SystemPart
from app.services.analyses import system_key
from app.services.reads import head_snapshot_of
from app.worker.context import HandlerEnv, HandlerResult, JobCancelled, PermanentJobError, ShutdownRequested
from app.worker.handlers.common import enabled_steps, event
from app.worker.persist import persist_outcome

MIN_REPOS = 2


def _resolve_part(analyses: AnalysisRepository, analysis_id: str) -> AnalysisRecord | None:
    record = analyses.get(analysis_id)
    error = record.error or {}
    if record.status == "cancelled" and error.get("reason") == "deduplicated":
        record = analyses.get(str(error["analysis_id"]))
    return record if record.status == "succeeded" else None


def handle(job: JobRecord, env: HandlerEnv) -> HandlerResult:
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
    plan = backend.registry.plan("system", enabled_steps(backend.config))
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
            locale=backend.settings.report_locale,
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
    summary = persist_outcome(backend, analysis_id, head.sha, outcome, data, plan.missing)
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
    backend.progress.emit(event(analysis_id, "done", {"summary": summary}))
    return HandlerResult("succeeded", {"analysis_id": analysis_id})
