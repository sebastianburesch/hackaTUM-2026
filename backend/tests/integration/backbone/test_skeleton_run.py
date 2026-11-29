"""Backbone acceptance B2 (Abschnitt 21): determinism (two runs with empty caches → identical report hash),
step-cache dedupe, system analysis of the ``fullstack-*`` pair."""

from pathlib import Path

import pytest

from app.bootstrap import Backend
from app.contracts.artifacts import Key
from app.domain.models.report import Report
from app.services.analyses import RepoInput
from tests.conftest import BackendFactory, drain

FIXTURE_URL = "https://github.com/reposcope-fixtures/{}"


def analyze(backend_factory: BackendFactory, repo: Path, name: str = "layered-java") -> tuple[Backend, str]:
    backend = backend_factory()
    project, _repos = backend.service.create_project(
        "Shop", [RepoInput(url=FIXTURE_URL.format(name), key=name)]
    )
    result = backend.service.request_analyses(project.id, local_paths={name: str(repo)})
    assert drain(backend) == 1
    return backend, result.analysis_ids[0]


@pytest.mark.slow  # nightly / on main and via `make determinism` (Abschnitt 0.5)
def test_determinism_two_runs_identical_report(
    backend_factory: BackendFactory, fixture_repos: dict[str, Path]
) -> None:
    first, a1 = analyze(backend_factory, fixture_repos["layered-java"])
    second, a2 = analyze(backend_factory, fixture_repos["layered-java"])
    r1 = first.artifacts.record(first.metadata.analyses.get(a1), Key.REPORT)
    r2 = second.artifacts.record(second.metadata.analyses.get(a2), Key.REPORT)
    assert r1 is not None and r2 is not None
    assert r1.content_hash == r2.content_hash
    f1 = first.artifacts.record(first.metadata.analyses.get(a1), Key.FINDINGS_ALL)
    f2 = second.artifacts.record(second.metadata.analyses.get(a2), Key.FINDINGS_ALL)
    assert f1 is not None and f2 is not None and f1.content_hash == f2.content_hash


def test_second_run_hits_step_cache_and_dedupes(
    backend_factory: BackendFactory, fixture_repos: dict[str, Path]
) -> None:
    backend, analysis_id = analyze(backend_factory, fixture_repos["layered-java"])
    analysis = backend.metadata.analyses.get(analysis_id)
    project_id = analysis.project_id
    again = backend.service.request_analyses(
        project_id,
        sha=analysis.commit_sha,
        local_paths={"layered-java": str(fixture_repos["layered-java"])},
    )
    assert again.deduplicated == (analysis_id,)
    assert again.job_ids == ()


def test_system_analysis_of_fullstack_pair(
    backend_factory: BackendFactory, fixture_repos: dict[str, Path]
) -> None:
    backend = backend_factory()
    project, _ = backend.service.create_project(
        "Petshop",
        [
            RepoInput(url=FIXTURE_URL.format("fullstack-backend"), key="backend", role="backend"),
            RepoInput(url=FIXTURE_URL.format("fullstack-frontend"), key="frontend", role="frontend"),
        ],
    )
    result = backend.service.request_analyses(
        project.id,
        local_paths={
            "backend": str(fixture_repos["fullstack-backend"]),
            "frontend": str(fixture_repos["fullstack-frontend"]),
        },
    )
    assert result.system_job_id is not None
    assert drain(backend) == 3
    system = backend.metadata.analyses.get(result.system_analysis_id)
    assert system.status == "succeeded", system.error
    assert system.system_key and len(system.system_parts or ()) == 2
    report = backend.artifacts.get(system, Key.REPORT, Report)
    assert report.meta.kind == "system"
    assert {r.key for r in report.meta.repos} == {"backend", "frontend"}
