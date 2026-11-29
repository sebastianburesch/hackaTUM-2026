"""BE-27 · one targeted test per step (Abschnitt 0.5) against the ``fullstack-*`` fixture artefacts."""

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.contracts.artifacts import SYSTEM_MERGED_KEYS
from app.domain.ids import endpoint_id, topic_id
from app.domain.models.common import CodeSpan
from app.domain.models.contracts import (
    ContractCall,
    ContractEndpoint,
    ContractIndex,
    ContractMatch,
    SpecEndpoints,
    TopicInfo,
)
from app.domain.models.dependencies import DeclaredDependency, Manifest, ManifestIndex
from app.domain.models.history import CommitLog, CommitRecord, FileChange, RepoHead
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile
from app.domain.models.syntax import SyntaxIndex
from app.domain.models.system import ConnectionKind, SystemGraph
from app.domain.models.views import SystemView
from app.pipeline.context import AnalysisRef
from app.pipeline.step import StepParams
from app.steps.system.analyze import AnalyzeSystemStep, SystemParams, SystemViewStep
from app.steps.system.link import LinkParams, SystemLinkStep
from app.steps.system.merge import SystemMergeStep
from tests.support import fixture_inputs, load_fixture_artifacts, make_context

BACK_SHA = "660f9972e9082a2694a3c4937ac73397183e9af5"
FRONT_SHA = "0176639030cdda526e8f3a667710e4b3e405cba6"
PARTS = (("backend", "a-backend", BACK_SHA), ("frontend", "a-frontend", FRONT_SHA))
CONTROLLER = "backend/src/main/java/de/example/petshop/owner/OwnerController.java"
API = "frontend/src/app/owners/owner-api.service.ts"


def system_ctx(step, tmp: Path, extra=None):  # type: ignore[no-untyped-def]
    ctx = make_context(step, "fullstack-system", tmp=tmp, extra_inputs=extra)
    analysis = AnalysisRef(
        id="sys",
        kind="system",
        project_id="p",
        repo_key="",
        head_sha="0" * 64,
        config_hash="0" * 64,
        system_parts=PARTS,
    )
    return dataclasses.replace(ctx, analysis=analysis)


def at(path: str, line: int) -> CodeSpan:
    repo = path.split("/")[0]
    return CodeSpan(
        repo=repo,
        path=path,
        start_line=line,
        end_line=line,
        commit_sha=BACK_SHA if repo == "backend" else FRONT_SHA,
    )


def contract_index() -> ContractIndex:
    """What BE-19 ``model.contracts`` yields for the system (incl. a frontend consumer of ``owners.created``)."""
    endpoints = (
        ContractEndpoint(
            id=endpoint_id("GET", "/api/owners"),
            method="GET",
            route="/api/owners",
            span=at(CONTROLLER, 18),
            framework="spring",
        ),
        ContractEndpoint(
            id=endpoint_id("POST", "/api/owners"),
            method="POST",
            route="/api/owners",
            span=at(CONTROLLER, 28),
            framework="spring",
        ),
    )
    calls = (
        ContractCall(
            id="c1", method="GET", route="/api/owners", span=at(API, 13), client_lib="angular_httpclient"
        ),
        ContractCall(
            id="c2", method="GET", route="/api/vets", span=at(API, 25), client_lib="angular_httpclient"
        ),
    )
    topic = TopicInfo(
        id=topic_id("owners.created"),
        name="owners.created",
        technology="kafka",
        producers=(at("backend/src/main/java/de/example/petshop/owner/OwnerService.java", 23),),
        consumers=(at("frontend/src/app/owners/owner-events.ts", 4),),
    )
    return ContractIndex(
        endpoints=endpoints,
        calls=calls,
        matches=(ContractMatch(call_id="c1", endpoint_id=endpoints[0].id, via="exact", confidence=1.0),),
        broken_calls=("c2",),
        orphan_endpoints=(endpoints[1].id,),
        topics=(topic,),
    )


def link_inputs() -> dict:  # type: ignore[type-arg]
    fixtures = load_fixture_artifacts(
        "fullstack-system", ["deps.manifests", "infra.services", "inventory.files"]
    )
    manifests = fixtures["deps.manifests"]
    assert isinstance(manifests, ManifestIndex)
    admin = Manifest(
        path="frontend/admin/package.json",
        ecosystem="npm",
        declared=(DeclaredDependency(name="@petshop/shared-model", version_spec="2.0.0", line=5),),
    )
    inventory = fixtures["inventory.files"]
    assert isinstance(inventory, FileInventory)
    protos = tuple(
        InventoryFile(path=f"{repo}/proto/owners.proto", blob=blob, size=10, file_class=FileClass.SOURCE)
        for repo, blob in (("backend", "a" * 40), ("frontend", "b" * 40))
    )
    start = datetime(2024, 9, 1, 9, tzinfo=UTC)
    commits = []
    for week in range(3):  # both ends of GET /api/owners change together three times within 48 h
        for _repo, path, hours in (("backend", CONTROLLER, 0), ("frontend", API, 30)):
            date = start + timedelta(days=7 * week, hours=hours)
            commits.append(
                CommitRecord(
                    sha=f"{week}{len(commits)}".ljust(40, "0"),
                    parents=(),
                    author_id="author:x",
                    author_date=date,
                    committer_date=date,
                    subject="feat: owners",
                    files=(FileChange(path=path),),
                )
            )
    commits.sort(key=lambda c: c.committer_date, reverse=True)
    return {
        "contracts.index": contract_index(),
        "deps.manifests": ManifestIndex(manifests=(*manifests.manifests, admin)),
        "infra.services": fixtures["infra.services"],
        "inventory.files": FileInventory(
            files=tuple(sorted((*inventory.files, *protos), key=lambda f: f.path))
        ),
        "history.commits": CommitLog(head_sha=commits[0].sha, commits=tuple(commits)),
    }


def linked(tmp: Path) -> SystemGraph:
    step = SystemLinkStep()
    graph = step.run(system_ctx(step, tmp, link_inputs()), LinkParams()).artifacts["system.graph"]
    assert isinstance(graph, SystemGraph)
    return graph


def test_merge_prefixes_repo_facts_like_the_system_fixture(tmp_path: Path) -> None:
    readers = {
        key: fixture_inputs(f"fullstack-{key}", SYSTEM_MERGED_KEYS, tmp=tmp_path / key)
        for key in ("backend", "frontend")
    }
    step = SystemMergeStep()
    ctx = dataclasses.replace(system_ctx(step, tmp_path / "ctx"), system_inputs=readers)
    merged = step.run(ctx, StepParams()).artifacts
    assert set(merged) == set(SYSTEM_MERGED_KEYS)
    expected = load_fixture_artifacts(
        "fullstack-system", ["inventory.files", "syntax.files", "repo.head", "history.commits"]
    )
    for key, model in (("inventory.files", FileInventory), ("syntax.files", SyntaxIndex)):
        got, want = merged[key], expected[key]
        assert isinstance(got, model) and isinstance(want, model)
        assert [f.path for f in got.files] == [f.path for f in want.files]
    head = merged["repo.head"]
    assert isinstance(head, RepoHead) and head.sha == FRONT_SHA and head.commit_count == 4
    log = merged["history.commits"]
    want_log = expected["history.commits"]
    assert isinstance(log, CommitLog) and isinstance(want_log, CommitLog)
    assert [c.sha for c in log.commits] == [c.sha for c in want_log.commits]
    specs = merged["contracts.specs"]
    assert isinstance(specs, SpecEndpoints)
    span = specs.endpoints[0].spec_span
    assert (span.repo, span.path, span.commit_sha) == (
        "backend",
        "backend/src/main/resources/openapi.yml",
        BACK_SHA,
    )


def test_link_detects_all_six_connection_kinds(tmp_path: Path) -> None:
    graph = linked(tmp_path)
    assert [r.key for r in graph.repos] == ["backend", "frontend"]
    assert [(r.key, r.role) for r in graph.repos] == [("backend", "backend"), ("frontend", "frontend")]
    kinds = {(c.kind, c.source_repo, c.target_repo): c for c in graph.connections}
    http = kinds[(ConnectionKind.HTTP, "frontend", "backend")]
    assert sorted((i.label, i.status) for i in http.items) == [
        ("GET /api/owners", "ok"),
        ("GET /api/vets", "broken"),
    ]
    library = kinds[(ConnectionKind.LIBRARY, "frontend", "backend")]
    assert {i.status for i in library.items} == {"version_drift"}  # 1.4.0 vs 2.0.0 among consumers
    assert kinds[(ConnectionKind.MESSAGING, "backend", "frontend")].items[0].label == "owners.created"
    assert kinds[(ConnectionKind.PROTO, "backend", "frontend")].items[0].status == "divergent"
    assert kinds[(ConnectionKind.INFRA, "frontend", "backend")].items[0].label == "http://backend:8080/api"
    assert kinds[(ConnectionKind.CO_CHANGE, "frontend", "backend")].items[0].status == "co_changed:3"


def test_analyze_system_reports_sys001_to_004(tmp_path: Path) -> None:
    graph = linked(tmp_path / "link")
    step = AnalyzeSystemStep()
    inputs = {"system.graph": graph, "contracts.index": contract_index()}
    result = step.run(system_ctx(step, tmp_path / "an", inputs), SystemParams())
    found = sorted((f.rule_id, f.entity_ids) for f in result.findings)
    assert found == [
        ("CON-002", ("endpoint:POST:/api/owners", "repo:backend")),
        ("SYS-001", (f"file:{API}", "repo:backend", "repo:frontend")),
        ("SYS-002", ("dep:npm:@petshop/shared-model", "repo:backend", "repo:frontend")),
        ("SYS-003", (f"file:{CONTROLLER}", f"file:{API}", "repo:backend", "repo:frontend")),
        (
            "SYS-004",
            (
                "file:backend/proto/owners.proto",
                "file:frontend/proto/owners.proto",
                "repo:backend",
                "repo:frontend",
            ),
        ),
    ]
    assert all(f.scope == "system" for f in result.findings)
    assert result.metrics is not None
    assert result.metrics.values("system.dependents")["repo:backend"] == 1
    # deterministic: same inputs, same findings
    again = step.run(system_ctx(step, tmp_path / "an2", inputs), SystemParams())
    assert [f.fingerprint for f in again.findings] == [f.fingerprint for f in result.findings]


def test_view_system_for_systems_and_monorepos(tmp_path: Path) -> None:
    step = SystemViewStep()
    view = step.run(
        system_ctx(step, tmp_path / "sys", {"system.graph": linked(tmp_path / "l")}), StepParams()
    ).artifacts["view.system"]
    assert isinstance(view, SystemView)
    assert not view.is_monorepo and len(view.connections) == 6
    assert {c.rule_id for c in view.findings} >= {"SYS-001"}  # from the fixture's findings.ranked_input

    # monorepo: the same contracts in one repository, sub-systems from repo.profile become the nodes
    profile = load_fixture_artifacts("fullstack-system", ["repo.profile"])["repo.profile"]
    mono = make_context(
        step,
        "layered-java",
        tmp=tmp_path / "mono",
        extra_inputs={"contracts.index": contract_index(), "repo.profile": profile},
    )
    mono_view = step.run(mono, StepParams()).artifacts["view.system"]
    assert isinstance(mono_view, SystemView)
    assert mono_view.is_monorepo
    assert [r.entity_id for r in mono_view.repos] == ["subsystem:backend", "subsystem:frontend"]
    assert {(c.kind.value, c.source_repo, c.target_repo) for c in mono_view.connections} == {
        ("http", "frontend", "backend"),
        ("messaging", "backend", "frontend"),
    }
