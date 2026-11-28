"""Shared pytest fixtures: deterministic fixture repos and an in-memory backend (no Postgres needed)."""

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from app.bootstrap import Backend, build_backend
from app.settings import Settings
from app.worker.handlers import HANDLERS
from app.worker.loop import Worker
from tests.fixtures.make_repos import all_specs, build_repo
from tests.support import BACKEND_DIR, FIXTURE_ARTIFACTS

os.environ.setdefault("CANARY_BIG_FILE_MB", "50")


@pytest.fixture(scope="session")
def fixture_repos(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    target = tmp_path_factory.mktemp("fixture-repos")
    specs = all_specs()
    names = ("layered-java", "fullstack-backend", "fullstack-frontend", "history-hotspot", "malicious")
    return {name: build_repo(specs[name], target) for name in names}


BackendFactory = Callable[..., Backend]


@pytest.fixture
def backend_factory(tmp_path: Path, fixture_repos: dict[str, Path]) -> Iterator[BackendFactory]:
    counter = {"n": 0}

    def make(stub: str | None = "layered-java", system_stub: str | None = "fullstack-system") -> Backend:
        counter["n"] += 1
        data = tmp_path / f"data-{counter['n']}"
        settings = Settings(
            database_url=None,
            data_dir=data,
            rules_dir=BACKEND_DIR / "rules",
            pipeline_config=BACKEND_DIR / "pipeline.yaml",
            fixtures_dir=FIXTURE_ARTIFACTS,
            git_hardening_dir=data / "git-hardening",
            allow_local_sources=True,
            local_source_roots=(next(iter(fixture_repos.values())).parent,),
            pipeline_stub_fixture=stub,
            pipeline_stub_fixture_system=system_stub,
            worker_id=f"test-worker-{counter['n']}",
        )
        return build_backend(settings)

    yield make


def drain(backend: Backend, max_jobs: int = 50) -> int:
    """Run queued jobs with a real worker until the queue is empty."""
    worker = Worker(backend, HANDLERS)
    processed = 0
    while processed < max_jobs and worker.run_once():
        processed += 1
    return processed
