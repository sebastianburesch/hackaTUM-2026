"""BE-25 · one targeted test per step against hand-built per-snapshot fixture artifacts (Abschnitt 0.5): a repo
that grows after the 2025-03-01 cutoff, gains a module cycle member, a new module and a changed API."""

import dataclasses
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.adapters.filesystem.cas import FilesystemArtifactStore
from app.adapters.memory.metadata import memory_metadata
from app.contracts.artifacts import producer_of
from app.domain.determinism import HeadClock
from app.domain.ids import module_id
from app.domain.models.analysis import CycleSummary, StructureSummary
from app.domain.models.common import CodeSpan
from app.domain.models.contracts import ContractEndpoint, ContractIndex
from app.domain.models.graph import ModuleInfo, ModulePartition
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.parse import ImportCoverage, LocEntry, LocTable
from app.domain.models.timeline import DriftReport, SnapshotList, SnapshotRef, TimelineSeriesSet
from app.domain.models.views import TimelineView
from app.pipeline.artifacts import RunArtifacts, ScopedReader
from app.pipeline.context import StepContext
from app.pipeline.step import NoParams, PipelineStep
from app.steps.timeline.drift import DriftParams, DriftStep
from app.steps.timeline.series import TimelineParams, TimelineStep
from app.steps.timeline.view import TimelineViewStep
from tests.support import make_context

CORE, UI, LEGACY, NEW = (module_id(m) for m in ("core", "ui", "legacy", "new"))
# (date, total code lines, module cycles, modularity Q, import resolution rate, endpoints)
PLAN = [
    ("2024-03-15", 1000, 1, 0.5, 0.9, ("GET /a", "POST /b")),
    ("2024-06-15", 1020, 1, 0.5, 0.9, ("GET /a", "POST /b")),
    ("2024-09-15", 980, 1, 0.5, 0.9, ("GET /a", "POST /b")),
    ("2024-12-15", 1000, 1, 0.5, 0.9, ("GET /a", "POST /b")),
    ("2025-02-20", 1010, 1, 0.5, 0.9, ("GET /a", "POST /b")),  # cutoff snapshot
    ("2025-05-01", 1500, 3, 0.5, 0.9, ("GET /a", "POST /b")),
    ("2025-07-01", 1600, 4, 0.7, 0.5, ("GET /a", "GET /c")),  # HEAD, import coverage jumps
]
SHAS = [f"{i + 1:040x}" for i in range(len(PLAN))]
HEAD = SHAS[-1]


def _snapshot_artifacts(i: int) -> dict[str, object]:
    _day, code, cycles, q, rate, endpoints = PLAN[i]
    after = i >= 5
    files = [("src/core/a.py", code // 2), ("src/ui/b.py", code - code // 2 - (100 if after else 0))]
    if after:
        files.append(("src/new/c.py", 100))
    modules = sorted({p.split("/")[1] for p, _ in files})
    members = (CORE, LEGACY, UI) if i == len(PLAN) - 1 else (CORE, UI)
    sha = SHAS[i]
    return {
        "metrics.loc": LocTable(
            files=tuple(
                LocEntry(path=p, language="python", code=n, comment=0, blank=0) for p, n in sorted(files)
            )
        ),
        "model.modules": ModulePartition(
            modules=tuple(ModuleInfo(id=module_id(m), name=m, file_count=1, code_lines=1) for m in modules),
            assignment={f"file:{p}": module_id(p.split("/")[1]) for p, _ in files},
            partition_reason="directories",
        ),
        "metrics/analyze.cycles": MetricTable(
            step_id="analyze.cycles",
            rows=(MetricRow(metric_id="module_cycle_count", entity_id="repo:", value=float(cycles)),),
        ),
        "structure.summary": StructureSummary(
            module_cycle_count=cycles,
            module_cycle_count_product=cycles,
            largest_module_cycle=len(members),
            file_cycle_count=0,
            largest_file_cycle=0,
            modularity_q=q,
            cycles=(CycleSummary(members=members, level="module", is_runtime=True, edge_count=2),),
        ),
        "coverage.imports": ImportCoverage(rows=(), resolution_rate=rate),
        "contracts.index": ContractIndex(
            endpoints=tuple(
                ContractEndpoint(
                    id=f"endpoint:{e.replace(' ', ':')}",
                    method=e.split()[0],  # type: ignore[arg-type]
                    route=e.split()[1],
                    span=CodeSpan(path="src/core/a.py", start_line=1, end_line=1, commit_sha=sha),
                    framework="fastapi",
                )
                for e in endpoints
            ),
            calls=(),
            matches=(),
        ),
    }


def _snapshots() -> SnapshotList:
    refs = []
    for i, (day, *_rest) in enumerate(PLAN):
        markers: tuple = ("head",) if i == len(PLAN) - 1 else ("cutoff",) if i == 4 else ("grid",)  # type: ignore[type-arg]
        refs.append(
            SnapshotRef(
                sha=SHAS[i],
                date=datetime.fromisoformat(day).replace(hour=12, tzinfo=UTC),
                is_head=i == len(PLAN) - 1,
                markers=markers,
                label="v1.0" if i == 2 else None,
            )
        )
    return SnapshotList(snapshots=tuple(refs), strategy="test", cutoff_date="2025-03-01")


def _context(step: PipelineStep, tmp: Path, history: dict[str, object]) -> StepContext:
    base = make_context(step, "layered-java", tmp=tmp / "base")
    artifacts = RunArtifacts(
        "fixture", "repo", FilesystemArtifactStore(tmp / "own"), memory_metadata().artifacts
    )
    for i, sha in enumerate(SHAS):
        artifacts.add_snapshot(sha)
        for key, model in _snapshot_artifacts(i).items():
            artifacts.write(sha, key, model, producer_of(key, "repo"))  # type: ignore[arg-type]
    for key, model in history.items():
        artifacts.write(None, key, model, producer_of(key, "repo"))  # type: ignore[arg-type]
    declared = tuple(step.requires) + tuple(step.optional_requires)
    reader = ScopedReader(artifacts, HEAD, declared, tuple(step.snapshot_requires), step.id)
    return dataclasses.replace(base, inputs=reader, clock=HeadClock(_snapshots().head.date))


@pytest.fixture
def series(tmp_path: Path) -> TimelineSeriesSet:
    step = TimelineStep()
    result = step.run(_context(step, tmp_path / "s", {"repo.snapshots": _snapshots()}), TimelineParams())
    value = result.artifacts["timeline.series"]
    assert isinstance(value, TimelineSeriesSet)
    return value


def _values(series: TimelineSeriesSet, metric: str, entity: str = "repo:") -> list[float | None]:
    found = next(
        s for s in (*series.series, *series.module_series) if (s.metric_id, s.entity_id) == (metric, entity)
    )
    return [p.value for p in found.points]


def test_timeline_normalizes_counts_and_tracks_the_growing_cycle(series: TimelineSeriesSet) -> None:
    assert _values(series, "loc_code") == [1000, 1020, 980, 1000, 1010, 1500, 1600]
    # count metric normalized per KLOC: 4 cycles in 1.6 KLOC
    assert _values(series, "module_cycle_count:per_kloc")[-1] == 2.5
    # the same cycle (member overlap, not fingerprint) grows from 2 to 3 modules [CA]
    cycle = f"cycle:{CORE},{LEGACY},{UI}"
    assert _values(series, "cycle_size", cycle) == [2, 2, 2, 2, 2, 2, 3]
    # the new module has no value before it existed (null, not 0)
    assert _values(series, "loc_code", NEW)[:5] == [None] * 5
    assert [(e.kind, e.label) for e in series.events] == [("cutoff", "01.03.2025")]


def test_drift_band_status_module_drift_and_api(series: TimelineSeriesSet, tmp_path: Path) -> None:
    step = DriftStep()
    ctx = _context(step, tmp_path / "d", {"repo.snapshots": _snapshots(), "timeline.series": series})
    report = step.run(ctx, DriftParams()).artifacts["timeline.drift"]
    assert isinstance(report, DriftReport)
    drift = {m.metric_id: m for m in report.metrics}
    loc = drift["loc_code"]
    # median 1000, MAD 10 → max(2·1.4826·10, 5 % · 1000) = 50
    assert loc.band is not None and (loc.band.median, loc.band.lower, loc.band.upper, loc.band.points) == (
        1000,
        950,
        1050,
        5,
    )
    assert (loc.status, loc.sustained, loc.delta_vs_baseline) == ("neutral", True, 600)
    assert (drift["module_cycle_count:per_kloc"].status, drift["module_cycle_count:per_kloc"].sustained) == (
        "bad",
        True,
    )
    assert "module_cycle_count" not in drift  # the raw count only grows with the repo
    assert drift["structure.modularity_q"].status == "emerging_good"
    # HEAD's import resolution rate jumped 0.9 → 0.5: flagged, drift resting on it has reduced confidence
    assert report.flagged_snapshots == (HEAD,) and loc.confidence == "reduced"
    modules = {(m.module_id, m.metric_id): m for m in report.modules}
    assert (modules[(CORE, "loc_code")].before, modules[(CORE, "loc_code")].after) == (505, 800)
    assert modules[(NEW, "loc_code")].before is None and modules[(NEW, "loc_code")].delta is None
    assert report.cutoff_sha == SHAS[4]
    assert report.api_stability is not None
    assert (report.api_stability.added, report.api_stability.removed) == (("GET /c",), ("POST /b",))

    view_step = TimelineViewStep()
    view_ctx = _context(view_step, tmp_path / "v", {"timeline.series": series, "timeline.drift": report})
    view = view_step.run(view_ctx, NoParams()).artifacts["view.timeline"]
    assert (
        isinstance(view, TimelineView) and view.cutoff_label == "01.03.2025" and view.drift == report.metrics
    )
