"""Postgres adapter (Abschnitt 10, 12.8): claim order, dependencies, dedupe, heartbeat/reaper, release, cancel,
dependency failure propagation, concurrent claims (SKIP LOCKED), and a skeleton run on Postgres.
Runs only with ``DATABASE_URL`` pointing at a migrated, disposable database."""

import os
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.adapters.postgres.repositories import postgres_metadata
from app.adapters.postgres.schema import metadata as schema
from app.bootstrap import build_backend
from app.services.analyses import RepoInput
from app.settings import Settings
from tests.conftest import drain
from tests.support import BACKEND_DIR, FIXTURE_ARTIFACTS

URL = os.environ.get("DATABASE_URL")
pytestmark = [pytest.mark.postgres, pytest.mark.skipif(not URL, reason="DATABASE_URL not set")]


@pytest.fixture
def pg() -> Iterator[object]:
    assert URL is not None
    engine = create_engine(URL)
    with engine.begin() as c:
        c.execute(text("TRUNCATE " + ", ".join(t.name for t in reversed(schema.sorted_tables)) + " CASCADE"))
    meta, _cache = postgres_metadata(engine, URL.replace("postgresql+psycopg://", "postgresql://"))
    yield meta
    meta.jobs.close()  # type: ignore[attr-defined]
    engine.dispose()


def test_claim_order_dependencies_and_dedupe(pg: object) -> None:
    jobs = pg.jobs  # type: ignore[attr-defined]
    low = jobs.enqueue("analyze", {"n": 1})
    high = jobs.enqueue("analyze", {"n": 2}, priority=5)
    dependent = jobs.enqueue("compare", {"n": 3}, depends_on=[low.id])
    assert (
        jobs.enqueue("analyze", {"n": 9}, dedupe_key="k").id
        == jobs.enqueue("analyze", {"n": 10}, dedupe_key="k").id
    )
    assert jobs.find_active("k") is not None
    first = jobs.claim("w1")
    assert first.id == high.id and first.attempts == 1
    second = jobs.claim("w1")
    assert second.id == low.id
    assert jobs.claim("w1").payload == {"n": 9}
    assert jobs.claim("w1") is None  # dependent waits for low
    jobs.complete(low.id, "w1", "succeeded")
    assert jobs.claim("w1").id == dependent.id


def test_failure_propagates_but_system_jobs_still_run(pg: object) -> None:
    jobs = pg.jobs  # type: ignore[attr-defined]
    a = jobs.enqueue("analyze", {}, max_attempts=1)
    b = jobs.enqueue("analyze", {})
    compare = jobs.enqueue("compare", {}, depends_on=[a.id])
    system = jobs.enqueue("system", {}, depends_on=[a.id, b.id])
    jobs.claim("w")
    jobs.complete(a.id, "w", "failed", error={"message": "boom"})
    assert jobs.get(compare.id).status == "failed"
    assert jobs.get(compare.id).error["reason"] == "dependency_failed"
    assert jobs.claim("w").id == b.id
    jobs.complete(b.id, "w", "succeeded")
    assert jobs.claim("w").id == system.id  # all dependencies terminal → system job runs


def test_retry_backoff_release_cancel_and_reaper(pg: object) -> None:
    jobs = pg.jobs  # type: ignore[attr-defined]
    job = jobs.enqueue("analyze", {})
    jobs.claim("w")
    jobs.complete(job.id, "w", "failed", error={"message": "transient"})
    retried = jobs.get(job.id)
    assert retried.status == "queued" and retried.run_after > datetime.now(UTC)
    other = jobs.enqueue("analyze", {"x": 1})
    claimed = jobs.claim("w")
    assert claimed.id == other.id
    jobs.release(other.id, "w")
    assert jobs.get(other.id).status == "queued" and jobs.get(other.id).attempts == 0
    assert jobs.request_cancel(other.id).status == "cancelled"
    stale = jobs.enqueue("analyze", {"stale": True})
    jobs.claim("w")
    engine = create_engine(URL or "")
    with engine.begin() as c:
        c.execute(
            text("UPDATE jobs SET heartbeat_at = now() - interval '5 minutes' WHERE id = :id"),
            {"id": stale.id},
        )
    engine.dispose()
    assert stale.id in jobs.reap(90)
    assert jobs.get(stale.id).status == "queued"
    assert jobs.heartbeat(stale.id, "w") is False


def test_concurrent_claims_are_exclusive(pg: object) -> None:
    jobs = pg.jobs  # type: ignore[attr-defined]
    created = {jobs.enqueue("parse_blobs", {"i": i}).id for i in range(30)}
    claimed: list[str] = []
    lock = threading.Lock()

    def worker(name: str) -> None:
        while (job := jobs.claim(name)) is not None:
            with lock:
                claimed.append(job.id)
            jobs.complete(job.id, name, "succeeded")

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(claimed) == sorted(created) and len(claimed) == len(set(claimed))


def test_skeleton_run_on_postgres(fixture_repos: dict[str, Path], tmp_path: Path) -> None:
    assert URL is not None
    engine = create_engine(URL)
    with engine.begin() as c:
        c.execute(text("TRUNCATE " + ", ".join(t.name for t in reversed(schema.sorted_tables)) + " CASCADE"))
    backend = build_backend(
        Settings(
            database_url=URL,
            data_dir=tmp_path / "data",
            rules_dir=BACKEND_DIR / "rules",
            pipeline_config=BACKEND_DIR / "pipeline.yaml",
            fixtures_dir=FIXTURE_ARTIFACTS,
            git_hardening_dir=tmp_path / "hardening",
            allow_local_sources=True,
            local_source_roots=(fixture_repos["layered-java"].parent,),
            pipeline_stub_fixture="layered-java",
            pipeline_stub_fixture_system="fullstack-system",
            worker_id="pg-worker",
        )
    )
    project, _ = backend.service.create_project(
        "Shop", [RepoInput(url="https://github.com/reposcope-fixtures/layered-java", key="layered-java")]
    )
    result = backend.service.request_analyses(
        project.id, local_paths={"layered-java": str(fixture_repos["layered-java"])}
    )
    assert drain(backend) == 1
    analysis = backend.metadata.analyses.get(result.analysis_ids[0])
    assert analysis.status == "succeeded", analysis.error
    page = backend.metadata.findings.query(
        analysis.id, __import__("app.ports.metadata", fromlist=["x"]).FindingFilter(), None, 2
    )
    assert page.items[0][1].rule_id == "ARCH-001" and page.next_cursor
    assert backend.metadata.step_runs.list_for_analysis(analysis.id)
    assert datetime.now(UTC) - analysis.finished_at < timedelta(minutes=5)
    backend.close()
    engine.dispose()
