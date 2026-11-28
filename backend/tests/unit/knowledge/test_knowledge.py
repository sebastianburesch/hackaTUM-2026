"""BE-15 · one targeted test per step against the ``history-hotspot`` fixture repo and fixture artifacts
(Abschnitt 0.5)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.domain.ids import edge_id, file_id, module_id
from app.domain.models.analysis import Hotspot, HotspotTable, KnowledgeSummary
from app.domain.models.findings import FindingList
from app.domain.models.graph import CodeGraph, Edge, EdgeKind, Entity, EntityKind, ModuleInfo, ModulePartition
from app.domain.models.history import CommitLog, CommitRecord, FileChange, OwnershipTable
from app.domain.models.metrics import MetricTable
from app.domain.models.views import TeamView
from app.pipeline.step import StepResult
from app.steps.knowledge.conway import ConwayParams, ConwayStep
from app.steps.knowledge.many_cooks import ManyCooksParams, ManyCooksStep
from app.steps.knowledge.ownership import (
    OwnershipModelParams,
    OwnershipModelStep,
    OwnershipParams,
    OwnershipStep,
)
from app.steps.knowledge.view import TeamViewParams, TeamViewStep
from tests.support import make_context
from tests.unit.knowledge.conftest import ERIN_ID, FINN_ID, GINA_ID, HistoryRepo, context

ENGINE, OLD = file_id("src/core/engine.py"), file_id("src/legacy/old.py")
MODULES = ModulePartition(
    modules=tuple(
        ModuleInfo(id=module_id(m), name=m, file_count=2, code_lines=1) for m in ("core", "legacy", "ui")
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


def _hotspot(fid: str, rank: int) -> Hotspot:
    return Hotspot(
        file_id=fid,
        revisions=10,
        complexity=50.0,
        complexity_metric="nloc",
        hotspot_score=0.9,
        rank=rank,
        is_candidate=True,
    )


def _ownership(repo: HistoryRepo, tmp: Path) -> OwnershipTable:
    step = OwnershipModelStep()
    ctx = context(step, {"history.commits": repo.log}, tmp, head_date=repo.head_date)
    table = step.run(ctx, OwnershipModelParams()).artifacts["history.ownership"]
    assert isinstance(table, OwnershipTable)
    return table


def _analyze(repo: HistoryRepo, tmp: Path) -> StepResult:
    step = OwnershipStep()
    hotspots = HotspotTable(window_days=365, hotspots=(_hotspot(ENGINE, 1), _hotspot(OLD, 2)))
    inputs = {
        "history.ownership": _ownership(repo, tmp / "model"),
        "model.modules": MODULES,
        "evolution.hotspots": hotspots,
    }
    return step.run(context(step, inputs, tmp, head_date=repo.head_date), OwnershipParams())


def test_model_ownership_doa_authors_of_the_engine(history_repo: HistoryRepo, tmp_path: Path) -> None:
    table = _ownership(history_repo, tmp_path)
    engine = next(f for f in table.files if f.file_id == ENGINE)
    doa = {a.author_id: a for a in engine.authors}
    # Erin created the engine and made 13 changes, Finn 17 (no FA), Gina 8: DOA per Fritz et al. 2014
    assert doa[ERIN_ID].doa_absolute == pytest.approx(3.293 + 1.098 + 0.164 * 13 - 0.321 * 3.258097, abs=1e-5)
    assert (doa[ERIN_ID].is_author, doa[FINN_ID].is_author, doa[GINA_ID].is_author) == (True, True, False)
    # the mass commit (110 generated files) and the bot commit create no knowledge
    assert not any("generated" in f.file_id for f in table.files)
    requirements = next(f for f in table.files if f.file_id == file_id("requirements.txt"))
    assert [a.author_id for a in requirements.authors] == [ERIN_ID]
    assert table.last_activity[ERIN_ID] < history_repo.head_date - timedelta(days=180)


def test_ownership_truck_factor_knowledge_loss_and_orphaned_hotspot(
    history_repo: HistoryRepo, tmp_path: Path
) -> None:
    result = _analyze(history_repo, tmp_path)
    summary = result.artifacts["knowledge.summary"]
    assert isinstance(summary, KnowledgeSummary)
    # Erin is the DOA author of all 12 files; without her 9 of 12 lose their last author → truck factor 1.
    # Erin is inactive > 180 days, so exactly the 9 files only she knows are lost.
    assert (summary.truck_factor, summary.knowledge_loss_share) == (1, 0.75)
    findings = [(f.rule_id, f.entity_ids, f.severity) for f in result.findings]
    # KNO-001 exactly for the orphaned legacy hotspot, not for the engine (Finn is active)
    assert [f for f in findings if f[0] == "KNO-001"] == [("KNO-001", (OLD,), "high")]
    # legacy (2 files, only Erin) depends on one – inactive – person
    assert [f for f in findings if f[0] == "KNO-002"] == [("KNO-002", (module_id("legacy"),), "high")]
    legacy = next(m for m in summary.modules if m.module_id == module_id("legacy"))
    assert (legacy.truck_factor, legacy.authors, legacy.knowledge_loss_share) == (1, 1, 1.0)


def _commit(n: int, author: int, date: datetime, paths: tuple[str, ...]) -> CommitRecord:
    return CommitRecord(
        sha=f"{n:040x}",
        parents=(f"{n + 1:040x}",),
        author_id=f"author:{author:012x}",
        author_date=date,
        committer_date=date,
        subject="feat: x",
        files=tuple(FileChange(path=p, added=3, deleted=1) for p in paths),
    )


def test_conway_gap_between_coupled_modules_with_separate_teams(tmp_path: Path) -> None:
    head = datetime(2025, 6, 1, tzinfo=UTC)
    # author 1 only works on module a, author 2 only on b (a imports b); authors 3 and 4 share module c
    plan = [(1, "a/x.py"), (2, "b/y.py"), (3, "c/z.py"), (4, "c/w.py")]
    commits = [
        _commit(i * 10 + k, author, head - timedelta(days=10 * i + k), (path,))
        for i in range(10)
        for k, (author, path) in enumerate(plan)
    ]
    log = CommitLog(head_sha=commits[0].sha, commits=tuple(commits))
    files = ("a/x.py", "b/y.py", "c/z.py", "c/w.py")
    partition = ModulePartition(
        modules=tuple(ModuleInfo(id=module_id(m), name=m, file_count=1, code_lines=1) for m in "abc"),
        assignment={file_id(p): module_id(p[0]) for p in files},
        partition_reason="directories",
    )
    x, y = file_id("a/x.py"), file_id("b/y.py")
    graph = CodeGraph(
        entities=tuple(Entity(id=file_id(p), kind=EntityKind.FILE, name=p) for p in sorted(files)),
        edges=(Edge(id=edge_id("imports", x, y), source=x, target=y, kind=EdgeKind.IMPORTS, weight=1),),
    )
    step = ConwayStep()
    inputs = {"history.commits": log, "model.modules": partition, "model.graph": graph}
    result = step.run(context(step, inputs, tmp_path, head_date=head), ConwayParams())
    assert [(f.rule_id, f.entity_ids) for f in result.findings] == [
        ("KNO-003", (module_id("a"), module_id("b")))
    ]
    assert result.findings[0].edge_ids == (edge_id("imports", x, y),)
    # CR = {(1,2), (3,4)}; only 3 and 4 coordinate (same module within 30 days) → congruence 0.5
    assert result.metrics is not None
    assert result.metrics.repo_value("socio_technical_congruence") == 0.5


def test_many_cooks_needs_minor_authors_and_recent_changes(tmp_path: Path) -> None:
    head = datetime(2025, 6, 1, tzinfo=UTC)
    commits = [_commit(n, 1, head - timedelta(days=n + 1), ("hot.py",)) for n in range(60)]
    commits += [_commit(100 + a, a, head - timedelta(days=70 + a), ("hot.py",)) for a in range(2, 6)]
    # cold.py: same author mix, but nothing changed in the last year
    commits += [_commit(200 + n, 1, head - timedelta(days=400 + n), ("cold.py",)) for n in range(60)]
    commits += [_commit(300 + a, a, head - timedelta(days=500 + a), ("cold.py",)) for a in range(2, 6)]
    commits.sort(key=lambda c: c.committer_date, reverse=True)
    log = CommitLog(head_sha=commits[0].sha, commits=tuple(commits))
    step = ManyCooksStep()
    result = step.run(context(step, {"history.commits": log}, tmp_path, head_date=head), ManyCooksParams())
    assert [(f.rule_id, f.entity_ids) for f in result.findings] == [("KNO-004", (file_id("hot.py"),))]
    assert result.metrics is not None
    assert result.metrics.values("minor_contributors")[file_id("cold.py")] == 4


def test_team_view_and_no_email_anywhere(history_repo: HistoryRepo, tmp_path: Path) -> None:
    ownership = _ownership(history_repo, tmp_path / "o")
    analyzed = _analyze(history_repo, tmp_path / "a")
    many = ManyCooksStep().run(
        context(
            ManyCooksStep(),
            {"history.commits": history_repo.log},
            tmp_path / "m",
            head_date=history_repo.head_date,
        ),
        ManyCooksParams(),
    )
    step = TeamViewStep()
    inputs = {
        "knowledge.summary": analyzed.artifacts["knowledge.summary"],
        "findings/analyze.ownership": FindingList(findings=analyzed.findings),
        "metrics/analyze.ownership": analyzed.metrics or MetricTable(step_id="analyze.ownership", rows=()),
    }
    view = step.run(context(step, inputs, tmp_path / "v", head_date=history_repo.head_date), TeamViewParams())
    team = view.artifacts["view.team"]
    assert isinstance(team, TeamView)
    assert team.truck_factor == 1
    assert [c.primary_entity for c in team.orphaned_hotspots] == [OLD]
    dumps = [
        ownership,
        *analyzed.artifacts.values(),
        *analyzed.findings,
        analyzed.metrics,
        team,
        many.metrics,
    ]
    text = json.dumps([m.model_dump(mode="json") for m in dumps if m is not None])
    assert "@" not in text and "example.com" not in text
    # fixture artifacts (layered-java) also render
    fixture_view = step.run(make_context(step, "layered-java"), TeamViewParams()).artifacts["view.team"]
    assert isinstance(fixture_view, TeamView) and fixture_view.proxy_note
