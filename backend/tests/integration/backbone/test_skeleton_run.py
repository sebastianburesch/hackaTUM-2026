"""Backbone acceptance B2 (Abschnitt 21): skeleton run on ``layered-java`` through all 7 stages with stub steps
(real backbone steps where they exist), typed report, determinism (two runs with empty caches → identical report
hash), system analysis of the ``fullstack-*`` pair."""

from pathlib import Path

import pytest

from app.bootstrap import Backend
from app.contracts.artifacts import Key
from app.domain.models.findings import FindingList
from app.domain.models.report import Report
from app.domain.models.scores import ScoreSet
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.language import LanguageRegistry
from app.pipeline.registry import StepRegistry
from app.pipeline.stubs import FixtureSource
from app.services.analyses import RepoInput
from app.steps import all_steps
from tests.conftest import BackendFactory, drain
from tests.support import FIXTURE_ARTIFACTS

FIXTURE_URL = "https://github.com/reposcope-fixtures/{}"


def analyze(
    backend_factory: BackendFactory, repo: Path, name: str = "layered-java", *, skeleton: bool = False
) -> tuple[Backend, str]:
    backend = backend_factory()
    if skeleton:
        backend.languages = LanguageRegistry(())
        backend.registry = StepRegistry(
            (step for step in all_steps() if step.module_id == "backbone"),
            stub_source=FixtureSource(FIXTURE_ARTIFACTS, name),
        )
    project, _repos = backend.service.create_project(
        "Shop", [RepoInput(url=FIXTURE_URL.format(name), key=name)]
    )
    result = backend.service.request_analyses(project.id, local_paths={name: str(repo)})
    assert drain(backend) == 1
    return backend, result.analysis_ids[0]


def test_skeleton_run_produces_typed_report(
    backend_factory: BackendFactory, fixture_repos: dict[str, Path]
) -> None:
    backend, analysis_id = analyze(backend_factory, fixture_repos["layered-java"], skeleton=True)
    analysis = backend.metadata.analyses.get(analysis_id)
    assert analysis.status == "succeeded", analysis.error
    report = backend.artifacts.get(analysis, Key.REPORT, Report)
    # the grade is whatever the scoring (BE-21) computes from the inputs; the report must carry it unchanged
    # (CCR-0004: was hard-coded "C" from the placeholder ratings of the fixture builder)
    scores = backend.artifacts.get(analysis, Key.SCORES, ScoreSet)
    assert report.overall.grade == scores.overall.grade
    assert report.meta.kind == "repo"

    runs = backend.metadata.step_runs.list_for_analysis(analysis_id)
    stages = {r.stage for r in runs}
    assert stages == {1, 2, 3, 4, 5, 6, 7}
    by_step = {r.step_id: r.status for r in runs if r.snapshot_sha == analysis.commit_sha or r.stage in (1,)}
    assert by_step["parse.syntax"] == "succeeded"  # real backbone step
    assert by_step["analyze.findings"] == "succeeded"
    assert by_step["model.graph"] == "stubbed"

    syntax = backend.artifacts.get(analysis, Key.SYNTAX_FILES, SyntaxIndex)
    assert {f.tier.value for f in syntax.files} == {"universal"}  # skeleton uses the empty test registry
    consolidated = backend.artifacts.get(analysis, Key.FINDINGS_ALL, FindingList)
    assert any(f.rule_id == "ARCH-001" for f in consolidated.findings)
    page = backend.metadata.findings.query(
        analysis_id,
        __import__("app.ports.metadata", fromlist=["FindingFilter"]).FindingFilter(),
        None,
        3,
    )
    assert page.items[0][1].rule_id == "ARCH-001"  # the module cycle is the top finding
    assert (
        backend.metadata.snippets.find(
            analysis_id,
            "",
            page.items[0][1].primary_span.path,
            page.items[0][1].primary_span.start_line,
            page.items[0][1].primary_span.end_line,
        )
        is not None
    )
    assert analysis.summary["stubbed"] is True
    assert analysis.coverage["stubbed_keys"]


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
    backend = backend_factory(stub="fullstack-backend")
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
