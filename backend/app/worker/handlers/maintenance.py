"""Backbone handlers ``parse_blobs``, ``robustness_check`` and ``refresh_check`` (Abschnitt 3.4)."""

from datetime import UTC, datetime

from app.contracts.artifacts import Key
from app.domain.algorithms.stats import jaccard
from app.domain.models.findings import RankedFingerprints
from app.domain.models.report import Report
from app.domain.models.timeline import SnapshotRef
from app.pipeline.context import AnalysisRef
from app.pipeline.runner import PipelineRunner, RunnerDeps
from app.ports.metadata import JobRecord
from app.services.reads import head_snapshot_of
from app.worker.context import HandlerEnv, HandlerResult, PermanentJobError
from app.worker.handlers.common import enabled_steps
from app.worker.prefetch import run_parse_blobs

TOP_K = 10


def handle_parse_blobs(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    parsed, failed = run_parse_blobs(env.backend, job.payload)
    return HandlerResult("succeeded", {"parsed": parsed, "failed": failed})


def _top10(report: Report, ranked: RankedFingerprints | None) -> list[str]:
    if ranked is not None:
        return [e.fingerprint for e in ranked.fix_first][:TOP_K]
    return list(report.top_findings)[:TOP_K]


def handle_robustness_check(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    """Repeat the analysis with empty caches in a fresh workspace; compare report hash and top-10 overlap
    (Abschnitt 9.10) [POC]. The result goes to ``analyses.robustness`` (never into the hashed report)."""
    backend = env.backend
    meta = backend.metadata
    analysis_id = str(job.payload["analysis_id"])
    original = meta.analyses.get(analysis_id)
    if original.kind != "repo" or original.commit_sha is None or original.commit_date is None:
        raise PermanentJobError("robustness checks are implemented for repo analyses", "not_supported")
    report_record = backend.artifacts.record(original, Key.REPORT)
    if report_record is None:
        raise PermanentJobError("the analysis has no report artifact", "no_report")
    repo = meta.projects.repository_by_id(original.repository_id or "")
    local_path = job.payload.get("local_path")
    mirror = backend.mirrors.ensure(backend.mirror_source(repo, str(local_path) if local_path else None))
    workspace = backend.workspace(job.id, mirror)
    isolated, blobs = backend.isolated_run_stores(workspace.root)
    try:
        isolated_analysis = isolated.analyses.create(
            project_id=original.project_id,
            repository_id=repo.id,
            kind="repo",
            config_hash=original.config_hash,
            pipeline_version=original.pipeline_version,
            commit_sha=original.commit_sha,
        )
        runner = PipelineRunner(
            plan=backend.registry.plan("repo", enabled_steps(backend.config)),
            config=backend.config,
            analysis=AnalysisRef(
                id=isolated_analysis.id,
                kind="repo",
                project_id=original.project_id,
                repo_key="",
                head_sha=original.commit_sha,
                config_hash=original.config_hash,
                repository_id=repo.id,
                repo_url=repo.repo_url,
            ),
            head=SnapshotRef(
                sha=original.commit_sha, date=original.commit_date, is_head=True, markers=("head",)
            ),
            deps=RunnerDeps(
                store=backend.store,
                artifact_index=isolated.artifacts,
                step_runs=isolated.step_runs,
                step_cache=isolated.step_cache,
                tools=backend.tools,
                git=backend.git(mirror),
                llm=backend.llm,
                data=backend.data_port(),
                links=backend.links({"": repo}),
                blobs=blobs,
                languages=backend.languages,
                rules=backend.rules,
                non_production=backend.non_production,
                progress=backend.progress,
                worktrees=workspace,
                log=env.log.bind(robustness_of=analysis_id),
                cancel_requested=env.cancel_check(job.id),
                deadline_monotonic=env.deadline_monotonic,
                locale=backend.settings.report_locale,
            ),
        )
        outcome = runner.run()
    finally:
        workspace.cleanup()
    rerun = outcome.artifacts.lookup(original.commit_sha, Key.REPORT)
    if rerun is None:
        raise PermanentJobError("the re-run produced no report", "no_report")
    original_report = backend.artifacts.get(original, Key.REPORT, Report)
    rerun_report = outcome.artifacts.load(rerun)
    assert isinstance(rerun_report, Report)
    original_ranked = backend.artifacts.maybe(original, Key.REPORT_TOP_FINDINGS, RankedFingerprints)
    rerun_ranked_record = outcome.artifacts.lookup(original.commit_sha, Key.REPORT_TOP_FINDINGS)
    rerun_ranked = outcome.artifacts.load(rerun_ranked_record) if rerun_ranked_record else None
    robustness = {
        "top10_jaccard": jaccard(
            _top10(original_report, original_ranked),
            _top10(rerun_report, rerun_ranked if isinstance(rerun_ranked, RankedFingerprints) else None),
        ),
        "report_hash_equal": rerun.content_hash == report_record.content_hash,
        "checked_at": datetime.now(UTC).isoformat(),
        "reference_analysis_id": analysis_id,
        "head_snapshot": head_snapshot_of(original),
    }
    meta.analyses.set_robustness(analysis_id, robustness)
    return HandlerResult("succeeded", {"analysis_id": analysis_id, **robustness})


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
