"""Backbone handlers ``parse_blobs`` and ``refresh_check`` (Abschnitt 3.4)."""

from app.ports.metadata import JobRecord
from app.worker.context import HandlerEnv, HandlerResult
from app.worker.prefetch import run_parse_blobs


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
