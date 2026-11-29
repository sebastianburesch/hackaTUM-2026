"""``make fixtures-frontend`` (Abschnitt 17.1): run a skeleton analysis of ``layered-java`` (and the
``fullstack-*`` system) in memory and record the REAL API responses as MSW fixtures in
``frontend/src/mocks/fixtures/``. IDs are replaced by stable ones so handlers can match them.

Usage: ``uv run python -m scripts.export_frontend_fixtures``
"""

import json
import re
import tempfile
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.bootstrap import build_backend
from app.services.analyses import RepoInput
from app.settings import Settings
from app.worker.handlers import HANDLERS
from app.worker.loop import Worker
from tests.fixtures.make_repos import all_specs, build_repo
from tests.support import BACKEND_DIR, FIXTURE_ARTIFACTS

OUT = BACKEND_DIR.parent / "frontend" / "src" / "mocks" / "fixtures"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        specs = all_specs()
        repos = {
            n: build_repo(specs[n], root / "repos")
            for n in ("layered-java", "fullstack-backend", "fullstack-frontend")
        }
        backend = build_backend(
            Settings(
                data_dir=root / "data",
                fixtures_dir=FIXTURE_ARTIFACTS,
                git_hardening_dir=root / "hardening",
                allow_local_sources=True,
                offline_mode=True,  # recordings must not depend on the network (OSV, registries, Codecov)
                local_source_roots=(root / "repos",),
                pipeline_stub_fixture="layered-java",
                pipeline_stub_fixture_system="fullstack-system",
            )
        )
        shop, _ = backend.service.create_project(
            "Shop (layered-java)",
            [
                RepoInput(
                    url="https://github.com/reposcope-fixtures/layered-java",
                    key="layered-java",
                    role="monorepo",
                )
            ],
        )
        repo_run = backend.service.request_analyses(
            shop.id, local_paths={"layered-java": str(repos["layered-java"])}
        )
        pet, _ = backend.service.create_project(
            "Petshop (System)",
            [
                RepoInput(
                    url="https://github.com/reposcope-fixtures/fullstack-backend",
                    key="backend",
                    role="backend",
                ),
                RepoInput(
                    url="https://github.com/reposcope-fixtures/fullstack-frontend",
                    key="frontend",
                    role="frontend",
                ),
            ],
        )
        system_run = backend.service.request_analyses(
            pet.id,
            local_paths={
                "backend": str(repos["fullstack-backend"]),
                "frontend": str(repos["fullstack-frontend"]),
            },
        )
        worker = Worker(backend, HANDLERS)
        while worker.run_once():
            pass

        ids: dict[str, str] = {
            shop.id: "demo-project",
            repo_run.analysis_ids[0]: "demo-analysis",
            pet.id: "demo-system-project",
            system_run.system_analysis_id or "": "demo-system-analysis",
        }
        for i, aid in enumerate(system_run.analysis_ids):
            ids[aid] = f"demo-system-part-{i + 1}"
        for i, jid in enumerate([*repo_run.job_ids, *system_run.job_ids, system_run.system_job_id or ""]):
            ids[jid] = f"demo-job-{i + 1}"

        def stable(value: Any) -> Any:
            text = json.dumps(value, ensure_ascii=False)
            text = UUID.sub(lambda m: ids.setdefault(m.group(0), f"demo-id-{len(ids) + 1}"), text)
            return json.loads(text)

        client = TestClient(create_app(backend))
        files: dict[str, Any] = {}

        def record(name: str, path: str, **params: Any) -> Any:
            response = client.get(path, params=params)
            if response.status_code >= 400:
                raise RuntimeError(f"{path}: {response.status_code} {response.text[:2000]}")
            files[name] = stable(response.json())
            return response.json()

        record("projects", "/api/v1/projects")
        record("version", "/api/v1/version")
        record("health", "/api/v1/health")
        for label, pid, aid in (
            ("", shop.id, repo_run.analysis_ids[0]),
            ("system.", pet.id, system_run.system_analysis_id or ""),
        ):
            record(f"{label}project", f"/api/v1/projects/{pid}")
            record(f"{label}analyses", f"/api/v1/projects/{pid}/analyses")
            analysis = record(f"{label}analysis", f"/api/v1/analyses/{aid}")
            record(f"{label}overview", f"/api/v1/analyses/{aid}/overview")
            record(f"{label}findings", f"/api/v1/analyses/{aid}/findings", limit=200)
            actions = client.post(f"/api/v1/analyses/{aid}/actions", json={"limit": 100})
            actions.raise_for_status()
            files[f"{label}actions"] = stable(actions.json())
            options = record("compare-options", f"/api/v1/analyses/{aid}/compare/options") if not label else None
            snaps = sorted(options["snapshots"], key=lambda s: s["date"]) if options else []
            if len(snaps) >= 2:
                record("compare", f"/api/v1/analyses/{aid}/compare", base=snaps[0]["sha"], head=snaps[-1]["sha"])
            for view in analysis["views"]:
                if view.startswith("view.images."):
                    continue
                record(f"{label}views/{view}", f"/api/v1/analyses/{aid}/views/{view}")
            for item in files[f"{label}findings"]["items"]:
                record(
                    f"{label}finding/{item['fingerprint']}",
                    f"/api/v1/analyses/{aid}/findings/{item['fingerprint']}",
                )
                if not label:  # finding origins exist for repository analyses only (CCR-0141)
                    record(
                        f"origin/{item['fingerprint']}",
                        f"/api/v1/analyses/{aid}/findings/{item['fingerprint']}/origin",
                    )
            if not label:  # erosion forensics exist for repository analyses only (CCR-0142)
                erosion = record("erosion", f"/api/v1/analyses/{aid}/erosion")
                for obj in erosion["objects"]:
                    record(f"erosion/{obj['fingerprint']}", f"/api/v1/analyses/{aid}/erosion/{obj['fingerprint']}")
        record("entity.module-order", f"/api/v1/analyses/{repo_run.analysis_ids[0]}/entities/module:order")
        record("job", f"/api/v1/jobs/{backend.metadata.analyses.get(repo_run.analysis_ids[0]).job_id}")
        record("llm-usage", "/api/v1/admin/llm-usage")

    if OUT.exists():
        for old in OUT.rglob("*.json"):
            old.unlink()
    for name, payload in sorted(files.items()):
        target = OUT / f"{name.replace(':', '%3A')}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
        )
    write_rounding_vectors()
    print(f"wrote {len(files)} fixtures to {OUT}")


def write_rounding_vectors() -> None:
    """Rounding parity vectors for ``frontend/src/lib/rounding.test.ts`` (Abschnitt 13.8)."""
    import random

    from app.domain.canonical import round_half_up

    rng = random.Random(42)  # noqa: S311 - deterministic test vectors, not crypto
    values = [
        0.5,
        1.5,
        2.5,
        -0.5,
        -1.5,
        1.005,
        2.675,
        0.125,
        0.375,
        1e-7,
        123456.7891235,
        0.1 + 0.2,
        1 / 3,
        2 / 3,
        -2.675,
        0.0,
        99.995,
        1.0000005,
        4.35,
        8.345,
    ]
    values += [rng.uniform(-1000, 1000) for _ in range(150)] + [
        round(rng.uniform(-10, 10), 7) for _ in range(80)
    ]
    cases = [
        {"value": v, "digits": d, "expected": round_half_up(v, d)} for v in values for d in (0, 1, 2, 3, 6)
    ]
    target = BACKEND_DIR.parent / "frontend" / "src" / "test" / "rounding-vectors.json"
    payload = {"generatedBy": "backend app.domain.canonical.round_half_up", "cases": cases}
    target.write_text(json.dumps(payload, indent=0) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
