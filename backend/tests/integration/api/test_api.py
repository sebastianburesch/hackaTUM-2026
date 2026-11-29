"""B5 acceptance (backend part): every read path of the shell works against the real API on a skeleton run."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.domain.models.forensics import ErosionReport
from app.domain.models.origins import FindingOrigin
from tests.conftest import BackendFactory, drain

URL = "https://github.com/reposcope-fixtures/layered-java"


@pytest.fixture
def api(backend_factory: BackendFactory, fixture_repos: dict[str, Path]) -> tuple[TestClient, str, str]:
    backend = backend_factory()
    client = TestClient(create_app(backend))
    created = client.post(
        "/api/v1/projects", json={"name": "Shop", "repos": [{"url": URL, "key": "layered-java"}]}
    )
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    project = backend.metadata.projects.get(pid)
    result = backend.service.request_analyses(
        project.id, local_paths={"layered-java": str(fixture_repos["layered-java"])}
    )
    drain(backend)
    return client, pid, result.analysis_ids[0]


def test_projects_and_validation(api: tuple[TestClient, str, str]) -> None:
    client, _pid, aid = api
    projects = client.get("/api/v1/projects").json()
    assert projects[0]["repos"][0]["owner"] == "reposcope-fixtures"
    assert projects[0]["latestAnalyses"][0]["id"] == aid
    bad = client.post("/api/v1/projects", json={"name": "x", "repos": [{"url": "ssh://github.com/a/b"}]})
    assert bad.status_code == 422 and bad.headers["content-type"].startswith("application/problem+json")
    assert (
        client.post(
            "/api/v1/projects", json={"name": "x", "repos": [{"url": "https://evil.example/a/b"}]}
        ).status_code
        == 422
    )
    assert client.get("/api/v1/projects/00000000-0000-0000-0000-000000000000").status_code == 404


def test_analysis_overview_views_and_caching(api: tuple[TestClient, str, str]) -> None:
    client, _pid, aid = api
    analysis = client.get(f"/api/v1/analyses/{aid}").json()
    assert analysis["status"] == "succeeded" and analysis["kind"] == "repo"
    assert {s["stage"] for s in analysis["stages"]} == {1, 2, 3, 4, 5, 6, 7}
    assert "view.overview" in analysis["views"]
    overview = client.get(f"/api/v1/analyses/{aid}/overview")
    assert overview.status_code == 200
    body = overview.json()
    assert 1 <= body["overall"]["score"] <= 100 and body["summary"]["text"]
    assert len(body["dimensions"]) == 6 and body["lastCommit"]["sha"]
    etag = overview.headers["etag"]
    assert client.get(f"/api/v1/analyses/{aid}/overview", headers={"If-None-Match": etag}).status_code == 304
    graph = client.get(f"/api/v1/analyses/{aid}/graph", params={"level": "module", "scope": "repo:"}).json()
    assert graph["nodes"] and graph["edges"]
    assert client.get(f"/api/v1/analyses/{aid}/views/view.dimension.modularity").status_code == 200
    assert client.get(f"/api/v1/analyses/{aid}/views/view.unknown").status_code == 404


def test_findings_detail_snippets(api: tuple[TestClient, str, str]) -> None:
    client, _pid, aid = api
    page = client.get(f"/api/v1/analyses/{aid}/findings", params={"limit": 3}).json()
    assert page["total"] > 3 and len(page["items"]) == 3 and page["nextCursor"]
    second = client.get(
        f"/api/v1/analyses/{aid}/findings", params={"limit": 3, "cursor": page["nextCursor"]}
    ).json()
    assert {f["fingerprint"] for f in second["items"]}.isdisjoint({f["fingerprint"] for f in page["items"]})
    only = client.get(f"/api/v1/analyses/{aid}/findings", params={"rule": "DES-002"}).json()
    assert [f["ruleId"] for f in only["items"]] == ["DES-002"]
    top = page["items"][0]
    detail = client.get(f"/api/v1/analyses/{aid}/findings/{top['fingerprint']}").json()
    assert detail["finding"]["links"]["primary"].startswith(
        "https://github.com/reposcope-fixtures/layered-java/blob/"
    )
    assert detail["snippets"] and detail["rule"]["id"] == "ARCH-001"
    span = top["primarySpan"]
    snippet = client.get(
        f"/api/v1/analyses/{aid}/snippet",
        params={"path": span["path"], "start": span["startLine"], "end": span["endLine"]},
    ).json()
    assert snippet["source"] == "snippets" and "import" in snippet["content"]
    assert (
        client.get(
            f"/api/v1/analyses/{aid}/snippet", params={"path": "../etc/passwd", "start": 1, "end": 2}
        ).status_code
        == 400
    )
    whole = client.get(f"/api/v1/analyses/{aid}/file", params={"path": span["path"]})
    assert whole.status_code == 200 and whole.json()["content"].startswith("package")
    entity = client.get(f"/api/v1/analyses/{aid}/entities/module:order").json()
    assert entity["entity"]["kind"] == "module" and entity["findingFingerprints"]


def test_finding_origin(api: tuple[TestClient, str, str]) -> None:
    client, _pid, aid = api
    top = client.get(f"/api/v1/analyses/{aid}/findings", params={"limit": 1}).json()["items"][0]
    url = f"/api/v1/analyses/{aid}/findings/{top['fingerprint']}/origin"
    first = client.get(url)
    assert first.status_code == 200, first.text
    origin = FindingOrigin.model_validate(first.json())
    assert origin.fingerprint == top["fingerprint"]
    assert origin.status in ("exact", "window", "predates_history", "not_applicable", "unknown")
    assert "@" not in first.text
    assert client.get(url).json() == first.json()
    missing = client.get(f"/api/v1/analyses/{aid}/findings/{'0' * 16}/origin")
    assert missing.status_code == 404


def test_erosion_forensics(api: tuple[TestClient, str, str]) -> None:
    client, _pid, aid = api
    first = client.get(f"/api/v1/analyses/{aid}/erosion")
    assert first.status_code == 200, first.text
    report = ErosionReport.model_validate(first.json())
    assert report.objects and {o.rule_id for o in report.objects} <= {
        "ARCH-001",
        "ARCH-002",
        "ARCH-003",
        "ARCH-007",
    }
    assert client.get(f"/api/v1/analyses/{aid}/erosion").json() == first.json()
    fp = report.objects[0].fingerprint
    single = client.get(f"/api/v1/analyses/{aid}/erosion/{fp}")
    assert single.status_code == 200 and single.json() == first.json()["objects"][0]
    assert client.get(f"/api/v1/analyses/{aid}/erosion/{'0' * 16}").status_code == 404
    other = client.get(f"/api/v1/analyses/{aid}/findings", params={"rule": "DES-002"}).json()["items"][0]
    assert client.get(f"/api/v1/analyses/{aid}/erosion/{other['fingerprint']}").status_code == 422


def test_jobs_health_version_openapi(api: tuple[TestClient, str, str]) -> None:
    client, _pid, aid = api
    job_id = client.get(f"/api/v1/analyses/{aid}").json()["jobId"]
    assert client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "succeeded"
    assert client.get("/api/v1/health").json() == {"status": "ok", "metadata": "memory"}
    version = client.get("/api/v1/version").json()
    assert "parse.syntax" in version["realSteps"] and version["stubFixture"] == "layered-java"
    schema = client.get("/api/v1/openapi.json").json()
    assert "/api/v1/analyses/{aid}/overview" in schema["paths"]
    events = client.get(f"/api/v1/analyses/{aid}/events")
    assert "event: done" in events.text
