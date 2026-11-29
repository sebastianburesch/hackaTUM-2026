"""Runs real analyses in-process (OPS-01) – the same backend, worker handlers and HTTP API as the stack.

Without ``DATABASE_URL`` the metadata lives in memory (benchmark); with ``DATABASE_URL``/``DATA_DIR`` of the stack
(``make precompute`` inside the worker image) the results land in the demo database and are served by the API.
"""

from __future__ import annotations

import dataclasses
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if (BACKEND / "app").is_dir() and str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))  # local checkout; inside the image `app` is installed under /app

import yaml  # noqa: E402
from calibrate import SystemSample  # noqa: E402

from app.bootstrap import Backend, build_backend  # noqa: E402
from app.contracts.artifacts import Key  # noqa: E402
from app.domain.models.history import CommitLog  # noqa: E402
from app.domain.models.parse import FunctionComplexityTable, LocTable  # noqa: E402
from app.domain.models.scores import ScoreSet  # noqa: E402
from app.ports.metadata import AnalysisRecord  # noqa: E402
from app.services.analyses import RepoInput  # noqa: E402
from app.settings import Settings, load_settings  # noqa: E402
from app.worker.handlers import HANDLERS  # noqa: E402
from app.worker.loop import Worker  # noqa: E402

BENCHMARK_DISABLED_STEPS = ("analyze.timeline", "explain.view.timeline", "analyze.drift")
"""Profile ``benchmark`` (Abschnitt 31): no timeline (HEAD only). "No LLM" comes from ``llm_provider=none`` –
the judge steps stay enabled because later steps require their (empty) outputs."""


def benchmark_pipeline(out: Path, base: Path = BACKEND / "pipeline.yaml") -> Path:
    """Copy of ``pipeline.yaml`` with the benchmark profile applied (the original stays untouched)."""
    cfg = yaml.safe_load(base.read_text(encoding="utf-8"))
    for step in BENCHMARK_DISABLED_STEPS:
        if step in cfg.get("steps", {}):
            cfg["steps"][step] = {**(cfg["steps"][step] or {}), "enabled": False}
    cfg["snapshots"] = {
        **cfg.get("snapshots", {}),
        "max_snapshots": 1,
        "include_tags": False,
        "pinned_dates": [],
    }
    out.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return out


def make_backend(
    *,
    data_dir: Path | None = None,
    pipeline: Path | None = None,
    local_root: Path | None = None,
    **overrides: Any,
) -> Backend:
    """Settings from the environment (like the worker), with explicit overrides for the tool's own runs."""
    settings = load_settings()
    changes: dict[str, Any] = dict(overrides)
    if data_dir is not None:
        changes["data_dir"] = data_dir
    if pipeline is not None:
        changes["pipeline_config"] = pipeline
    if local_root is not None:
        changes["allow_local_sources"] = True
        changes["local_source_roots"] = (local_root,)
    settings = dataclasses.replace(settings, **changes) if changes else settings
    if settings.git_hardening_dir is None:
        settings = dataclasses.replace(settings, git_hardening_dir=settings.data_dir / "git-hardening")
    return build_backend(settings)


def drain(backend: Backend, *, log: bool = True) -> None:
    """Run queued jobs until the queue is empty (the in-process worker of the tool)."""
    worker = Worker(backend, HANDLERS)
    while worker.run_once():
        if log:
            print(".", end="", flush=True)
    if log:
        print()


@dataclasses.dataclass
class Run:
    project_id: str
    analysis: AnalysisRecord
    wall_s: float


def analyze(
    backend: Backend,
    name: str,
    url: str,
    *,
    key: str = "main",
    local_path: Path | None = None,
    sha: str | None = None,
) -> Run:
    project, _ = backend.service.create_project(name, [RepoInput(url=url, key=key, role="monorepo")])
    started = time.monotonic()
    result = backend.service.request_analyses(
        project.id, sha=sha, local_paths={key: str(local_path)} if local_path else None
    )
    drain(backend)
    analysis = backend.metadata.analyses.get(result.analysis_ids[0])
    return Run(project.id, analysis, time.monotonic() - started)


def reanalyze(
    backend: Backend, run: Run, *, local_path: Path | None = None, key: str = "main"
) -> float | None:
    """Follow-up analysis of another commit (the parent of HEAD) with the caches of the first run warm
    (Abschnitt 31 "Folgeanalyse"). The same SHA again would only be deduplicated. ``None`` = no parent commit."""
    commits = backend.artifacts.maybe(run.analysis, Key.HISTORY_COMMITS, CommitLog)
    parent = (
        next((c.sha for c in commits.commits if c.sha != run.analysis.commit_sha), None) if commits else None
    )
    if parent is None:
        return None
    started = time.monotonic()
    backend.service.request_analyses(
        run.project_id, sha=parent, local_paths={key: str(local_path)} if local_path else None
    )
    drain(backend)
    return time.monotonic() - started


def robustness(
    backend: Backend, analysis: AnalysisRecord, *, local_path: Path | None = None
) -> Mapping[str, Any] | None:
    """Top-10 Jaccard and report hash of a second run with empty caches (backbone handler ``robustness_check``)."""
    if local_path is None:
        backend.service.request_robustness_check(analysis.id)
    else:  # the service has no local-path parameter; the handler honours it in the payload (ALLOW_LOCAL_SOURCES)
        backend.metadata.jobs.enqueue(
            "robustness_check",
            {"analysis_id": analysis.id, "local_path": str(local_path)},
            dedupe_key=f"robustness:{analysis.id}",
        )
    drain(backend)
    return backend.metadata.analyses.get(analysis.id).robustness


def step_durations(backend: Backend, analysis: AnalysisRecord) -> list[dict[str, Any]]:
    rows = backend.metadata.step_runs.list_for_analysis(analysis.id)
    return [
        {
            "step_id": r.step_id,
            "module": r.module_id,
            "snapshot": r.snapshot_sha,
            "status": str(r.status),
            "duration_ms": r.duration_ms,
        }
        for r in rows
    ]


def total_loc(backend: Backend, analysis: AnalysisRecord) -> int:
    table = backend.artifacts.maybe(analysis, Key.METRICS_LOC, LocTable)
    return sum(table.code_lines().values()) if table else 0


def sample(
    backend: Backend, run: Run, *, url: str, language: str, size_class: str, name: str
) -> SystemSample:
    """Everything the calibration needs from one finished analysis."""
    a = run.analysis
    functions = backend.artifacts.maybe(a, Key.COMPLEXITY_FUNCTIONS, FunctionComplexityTable)
    scores = backend.artifacts.maybe(a, Key.SCORES, ScoreSet)
    units: dict[str, list[tuple[float, int]]] = {}
    if functions:
        units["unit_complexity"] = [(f.ccn, f.nloc) for f in functions.functions]
        units["unit_size"] = [(f.nloc, f.nloc) for f in functions.functions]
    metrics: dict[str, float | None] = {}
    dimensions: dict[str, float | None] = {}
    if scores:
        for dim in scores.dimensions:
            dimensions[str(dim.dimension)] = dim.score
            for sub in dim.sub_ratings:
                metrics.setdefault(sub.metric_id, sub.value)
    return SystemSample(
        name=name,
        url=url,
        language=language,
        size_class=size_class,
        sha=a.commit_sha or "",
        loc=total_loc(backend, a),
        units=units,
        metrics=metrics,
        dimensions=dimensions,
    )


def git_remote(path: Path) -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(path), "remote", "get-url", "origin"],  # noqa: S607 – git from PATH
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


def settings_summary(settings: Settings) -> dict[str, Any]:
    return {
        "database": "postgres" if settings.database_url else "in-memory",
        "data_dir": str(settings.data_dir),
        "offline_mode": settings.offline_mode,
        "llm_provider": settings.llm_provider,
    }
