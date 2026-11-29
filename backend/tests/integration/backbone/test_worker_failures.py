"""A job that fails for good must finish its analysis as ``failed`` and notify SSE clients – found in the compose
end-to-end run, where an infrastructure error left the analysis ``running`` forever."""

from pathlib import Path
from typing import Any

from app.adapters.progress import BroadcastProgress
from app.ports.metadata import JobRecord
from app.services.analyses import RepoInput
from app.worker.context import HandlerEnv, HandlerResult, PermanentJobError
from app.worker.handlers import HANDLERS
from app.worker.loop import Worker
from tests.conftest import BackendFactory


def _history(backend: Any, analysis_id: str) -> list[str]:
    assert isinstance(backend.progress, BroadcastProgress)
    return [e["event"] for e in backend.progress.history(analysis_id)]


def _request(backend: Any, repo: Path) -> str:
    project, _ = backend.service.create_project(
        "x", [RepoInput(url="https://github.com/reposcope-fixtures/layered-java", key="layered-java")]
    )
    result = backend.service.request_analyses(project.id, local_paths={"layered-java": str(repo)})
    return str(result.analysis_ids[0])


def test_permanent_failure_marks_analysis_failed(
    backend_factory: BackendFactory, fixture_repos: dict[str, Path]
) -> None:
    backend = backend_factory()
    analysis_id = _request(backend, fixture_repos["layered-java"])

    def broken(job: JobRecord, env: HandlerEnv) -> HandlerResult:
        backend.metadata.analyses.set_status(str(job.payload["analysis_id"]), "running")
        raise PermanentJobError("infrastructure is broken", "broken")

    worker = Worker(backend, {**HANDLERS, "analyze": broken})
    assert worker.run_once()

    analysis = backend.metadata.analyses.get(analysis_id)
    assert analysis.status == "failed"
    assert analysis.error is not None and analysis.error["reason"] == "broken"
    assert _history(backend, analysis_id)[-1] == "failed"


def test_retryable_failure_keeps_analysis_open_until_last_attempt(
    backend_factory: BackendFactory, fixture_repos: dict[str, Path]
) -> None:
    backend = backend_factory()
    analysis_id = _request(backend, fixture_repos["layered-java"])

    def flaky(job: JobRecord, env: HandlerEnv) -> HandlerResult:
        backend.metadata.analyses.set_status(str(job.payload["analysis_id"]), "running")
        raise OSError("read-only file system")

    worker = Worker(backend, {**HANDLERS, "analyze": flaky})
    assert worker.run_once()
    # A retry is scheduled: the analysis is not final yet and no "failed" event was sent.
    assert backend.metadata.analyses.get(analysis_id).status == "running"
    assert "failed" not in _history(backend, analysis_id)
