"""BE-14 · one targeted test per step against the ``history-hotspot`` fixture repo (Abschnitt 0.5)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.domain.ids import edge_id, file_id, module_id
from app.domain.models.analysis import Calibration, HotspotTable, ProcessMetrics, SurvivalCurves
from app.domain.models.graph import CodeGraph, Edge, EdgeKind, Entity, EntityKind, ModuleInfo, ModulePartition
from app.domain.models.history import CoChangeTable, CommitLog, CommitRecord, FileChange
from app.domain.models.testing import TestInventory
from app.domain.models.timeline import SnapshotList, SnapshotRef
from app.domain.models.views import HotspotsView
from app.pipeline.step import StepResult
from app.steps.evolution._common import HistoryParams, module_lookup, rename_map, window_commits
from app.steps.evolution.cochange import CoChangeParams, CoChangeStep
from app.steps.evolution.coupling import ChangeCouplingParams, ChangeCouplingStep
from app.steps.evolution.hotspots import (
    CalibrationParams,
    CalibrationStep,
    HotspotParams,
    HotspotsStep,
    HotspotsViewStep,
    HotspotViewParams,
)
from app.steps.evolution.process import (
    AmplificationParams,
    ChangeAmplificationStep,
    ChangeEntropyStep,
    ProcessParams,
    ProcessStep,
    ReworkParams,
    ReworkStep,
    rework,
)
from app.steps.evolution.survival import SurvivalParams, SurvivalStep
from app.steps.evolution.szz import SzzParams, SzzStep
from tests.support import make_context
from tests.unit.evolution.conftest import CONFIG, ENGINE, SETTINGS, HistoryRepo, context

MODULES = ModulePartition(
    modules=tuple(
        ModuleInfo(id=module_id(m), name=m, file_count=1, code_lines=1) for m in ("core", "legacy", "ui")
    ),
    assignment={
        file_id(f"src/{m}/{name}.py"): module_id(m)
        for m, names in {
            "core": ("engine", "config"),
            "ui": ("widgets", "settings"),
            "legacy": ("old", "report"),
        }.items()
        for name in names
    },
    partition_reason="directories",
)


def _rules(result: StepResult) -> list[tuple[str, tuple[str, ...]]]:
    return [(f.rule_id, f.entity_ids) for f in result.findings]


def test_cochange_finds_config_settings_pair(history_repo: HistoryRepo, tmp_path: Path) -> None:
    step = CoChangeStep()
    ctx = context(step, {"history.commits": history_repo.log}, tmp_path, head_date=history_repo.head_date)
    table = step.run(ctx, CoChangeParams()).artifacts["history.cochange"]
    assert isinstance(table, CoChangeTable)
    pair = next(p for p in table.pairs if (p.a, p.b) == (CONFIG, SETTINGS))
    # config.py and settings.py change together every 4th engine commit (9×) and never alone
    assert (pair.shared_revisions, pair.degree, pair.coupling_min) == (9, 1.0, 1.0)
    # the mass commit (110 generated files) and the bot commit never enter the co-change table
    assert not any("generated" in f or "requirements" in f for f in table.revisions)


def test_hotspots_ranks_engine_first_and_flags_missing_tests(
    history_repo: HistoryRepo, tmp_path: Path
) -> None:
    step = HotspotsStep()
    inputs = {
        "history.commits": history_repo.log,
        "metrics.loc": history_repo.loc,
        "tests.inventory": TestInventory(files=()),
    }
    result = step.run(context(step, inputs, tmp_path, head_date=history_repo.head_date), HotspotParams())
    table = result.artifacts["evolution.hotspots"]
    assert isinstance(table, HotspotTable)
    top = table.hotspots[0]
    assert (top.file_id, top.rank, top.is_candidate, top.complexity_metric) == (ENGINE, 1, True, "nloc")
    assert ("EVO-001", (ENGINE,)) in _rules(result) and ("TST-003", (ENGINE,)) in _rules(result)
    assert table.pareto_change_share is not None and table.pareto_change_share >= 0.8


def test_calibration_measures_top_hotspots_against_later_fixes(
    history_repo: HistoryRepo, tmp_path: Path
) -> None:
    step = CalibrationStep()
    inputs = {"history.commits": history_repo.log, "metrics.loc": history_repo.loc}
    calibration = step.run(
        context(step, inputs, tmp_path, head_date=history_repo.head_date), CalibrationParams()
    )
    cal = calibration.artifacts["evolution.calibration"]
    assert isinstance(cal, Calibration)
    fixes = sum(
        c.is_bugfix and c.committer_date > cal.test_window[0]
        for c in history_repo.log.commits
        if not c.is_bot
    )
    assert cal.bugfix_commits_in_test_window == fixes > 0
    assert cal.precision_at_10 is not None and cal.base_rate is not None
    assert cal.lift == round(cal.precision_at_10 / cal.base_rate, 6)


def test_change_coupling_reports_hidden_pair_without_dependency(
    history_repo: HistoryRepo, tmp_path: Path
) -> None:
    cochange_step = CoChangeStep()
    ctx = context(
        cochange_step, {"history.commits": history_repo.log}, tmp_path / "c", head_date=history_repo.head_date
    )
    cochange = cochange_step.run(ctx, CoChangeParams()).artifacts["history.cochange"]
    files = [e.path for e in history_repo.loc.files]
    # engine.py really imports config.py; config.py and settings.py share no import path
    graph = CodeGraph(
        entities=tuple(Entity(id=file_id(p), kind=EntityKind.FILE, name=p.rsplit("/", 1)[-1]) for p in files),
        edges=(
            Edge(
                id=edge_id("imports", ENGINE, CONFIG),
                source=ENGINE,
                target=CONFIG,
                kind=EdgeKind.IMPORTS,
                weight=1,
            ),
        ),
    )
    step = ChangeCouplingStep()
    inputs = {"history.cochange": cochange, "model.graph": graph, "model.modules": MODULES}
    result = step.run(
        context(step, inputs, tmp_path, head_date=history_repo.head_date), ChangeCouplingParams()
    )
    hidden = {f.entity_ids for f in result.findings if f.rule_id == "EVO-002"}
    assert (CONFIG, SETTINGS) in hidden and (ENGINE, CONFIG) not in hidden


def _commit(n: int, date: datetime, paths: tuple[str, ...], subject: str = "feat: x") -> CommitRecord:
    return CommitRecord(
        sha=f"{n:040x}",
        parents=(f"{n + 1:040x}",),
        author_id="author:000000000001",
        author_date=date,
        committer_date=date,
        subject=subject,
        files=tuple(FileChange(path=p, added=10, deleted=2) for p in paths),
    )


def test_change_amplification_flags_increasing_trend(tmp_path: Path) -> None:
    # quarter q touches 1 + q // 2 modules: a strictly growing breadth over 8 quarters
    start = datetime(2023, 1, 15, tzinfo=UTC)
    files = ["src/core/engine.py", "src/ui/widgets.py", "src/legacy/old.py"]
    commits = [
        _commit(q * 10 + i, start + timedelta(days=91 * q + i), tuple(files[: min(3, 1 + q // 3)]))
        for q in range(8)
        for i in range(3)
    ]
    log = CommitLog(head_sha=commits[-1].sha, commits=tuple(reversed(commits)))
    step = ChangeAmplificationStep()
    ctx = context(
        step,
        {"history.commits": log, "model.modules": MODULES},
        tmp_path,
        head_date=commits[-1].committer_date,
    )
    result = step.run(ctx, AmplificationParams())
    assert _rules(result) == [("EVO-003", ("repo:",))]
    assert result.metrics is not None and result.metrics.repo_value("cross_module_commit_share") is not None


def test_change_entropy_is_normalized(history_repo: HistoryRepo, tmp_path: Path) -> None:
    step = ChangeEntropyStep()
    ctx = context(step, {"history.commits": history_repo.log}, tmp_path, head_date=history_repo.head_date)
    result = step.run(ctx, HistoryParams())
    assert result.metrics is not None
    value = result.metrics.repo_value("change_entropy")
    # most months only touch engine.py (entropy 0); the median stays within the normalized range
    assert value is not None and 0.0 <= value <= 1.0


def test_szz_traces_engine_fixes_to_inducing_commits(history_repo: HistoryRepo, tmp_path: Path) -> None:
    step = SzzStep()
    inputs = {"history.commits": history_repo.log, "metrics.loc": history_repo.loc, "model.modules": MODULES}
    ctx = context(step, inputs, tmp_path, head_date=history_repo.head_date, git=history_repo.git)
    result = step.run(ctx, SzzParams())
    assert result.metrics is not None
    defects = result.metrics.values("defects")
    assert defects[ENGINE] is not None and defects[ENGINE] == max(v or 0 for v in defects.values())
    assert ("EVO-004", (ENGINE,)) in _rules(result)


def test_survival_curves_from_snapshot_blames(history_repo: HistoryRepo, tmp_path: Path) -> None:
    ordered = list(reversed(history_repo.log.commits))
    picks = [*ordered[::8], ordered[-1]]
    snapshots = SnapshotList(
        snapshots=tuple(
            SnapshotRef(sha=c.sha, date=c.committer_date, is_head=c is ordered[-1]) for c in picks
        ),
        strategy="test",
        cutoff_date="2025-03-01",
    )
    step = SurvivalStep()
    inputs = {"history.commits": history_repo.log, "repo.snapshots": snapshots}
    ctx = context(step, inputs, tmp_path, head_date=history_repo.head_date, git=history_repo.git)
    curves = step.run(ctx, SurvivalParams()).artifacts["evolution.survival"]
    assert isinstance(curves, SurvivalCurves)
    assert [c.cohort for c in curves.curves] == ["all", "before_2025-03-01", "after_2025-03-01"]
    survival = [p.survival for p in curves.curves[0].points]
    assert survival[0] == 1.0 and survival == sorted(survival, reverse=True) and survival[-1] < 1.0


def test_rework_counts_rewrites_within_21_days_only(history_repo: HistoryRepo) -> None:
    params = HistoryParams()
    log = history_repo.log
    commits = window_commits(log, params, history_repo.head_date, None)
    result = rework(commits, rename_map(log), module_lookup(MODULES), 21, history_repo.head_date)
    # the regular engine edits are exactly 21 days apart and therefore not rework; only the rewrite 7 days after
    # engine step 14 (lines added 2024-03-25) and engine step 15 two weeks after that rewrite (lines added
    # 2024-04-01) are; rework is attributed to the month the lines were added
    assert {m for m, t in result.by_month.items() if t.reworked} == {"2024-03", "2024-04"}


def test_rework_step_reports_module_rate(history_repo: HistoryRepo, tmp_path: Path) -> None:
    step = ReworkStep()
    inputs = {"history.commits": history_repo.log, "model.modules": MODULES}
    result = step.run(context(step, inputs, tmp_path, head_date=history_repo.head_date), ReworkParams())
    assert result.metrics is not None and result.metrics.repo_value("rework_rate") is not None


def test_process_bundles_monthly_commit_shape(history_repo: HistoryRepo, tmp_path: Path) -> None:
    step = ProcessStep()
    inputs = {"history.commits": history_repo.log, "model.modules": MODULES}
    result = step.run(context(step, inputs, tmp_path, head_date=history_repo.head_date), ProcessParams())
    process = result.artifacts["evolution.process"]
    assert isinstance(process, ProcessMetrics)
    assert all(m.conventional_commit_share == 1.0 for m in process.months)
    assert any((m.bugfix_share or 0) > 0 for m in process.months)
    assert process.top_module_pairs[0][:2] == (module_id("core"), module_id("ui"))


def test_hotspots_view_from_fixture() -> None:
    step = HotspotsViewStep()
    view = step.run(make_context(step, "layered-java"), HotspotViewParams()).artifacts["view.hotspots"]
    assert isinstance(view, HotspotsView)
    assert view.hotspots and view.hotspots[0].rank == 1
