"""Erosion forensics against a real git history (CCR-0142).

1. a → b · 2. (branch ``feature``) b → a, merged as ``Merge pull request #12`` – the cycle closes ·
3. c → a and b → c – the cycle grows to three modules (new fingerprint) · 4. twelve ``fix:`` commits changing a and b,
three one-sided fixes · 5. a bot fix and a mass-change fix (both ignored).
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.git.cli_git import CliGit
from app.adapters.links.providers import RepoLinkProvider, RepoLocation
from app.domain.ids import author_id
from app.domain.models.common import CodeSpan, Dimension, Severity
from app.domain.models.findings import Finding, FindingList
from app.domain.models.history import CommitLog, CommitRecord, FileChange
from app.domain.models.timeline import SnapshotRef
from app.forensics import ForensicsContext, draft, finish
from app.forensics.cost import HistoryIndex
from app.origins import OriginContext, trace
from app.ports.git import LogSpec
from tests.fixtures.fixture_facts import tool_runner
from tests.fixtures.make_repos import build_repo
from tests.fixtures.repo_spec import Author, Commit, RepoSpec

DEV = Author("Dana Dev", "dana@example.com")
BOT = Author("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com")
START = datetime(2023, 1, 1, 10, tzinfo=UTC)


def day(n: int) -> str:
    return (START + timedelta(days=n)).isoformat()


def history() -> tuple[Commit, ...]:
    a, b = "x = 1\nimport b\n", "y = 1\nimport a\nimport c\n"
    commits = [
        Commit(day(0), DEV, "Initial modules", {"src/a.py": a, "src/b.py": "y = 1\n"}),
        Commit(day(31), DEV, "b uses a", {"src/b.py": "y = 1\nimport a\n"}, branch="feature"),
        Commit(day(32), DEV, "Merge pull request #12 from dev/feature", {}, merge=True),
        Commit(day(150), DEV, "c joins the cycle", {"src/c.py": "import a\n", "src/b.py": b}),
    ]
    for i in range(12):  # boundary fixes: a and b together
        a, b = a + f"# a{i}\n", b + f"# b{i}\n"
        commits.append(
            Commit(day(160 + i * 10), DEV, f"fix: order rounding {i}", {"src/a.py": a, "src/b.py": b})
        )
    for i in range(3):  # one-sided fixes
        a += f"# one-sided {i}\n"
        commits.append(Commit(day(300 + i * 5), DEV, f"fix: a only {i}", {"src/a.py": a}))
    a, b = a + "# bot\n", b + "# bot\n"
    commits.append(Commit(day(320), BOT, "fix: bump dependency", {"src/a.py": a, "src/b.py": b}))
    a, b = a + "# fmt\n", b + "# fmt\n"
    commits.append(Commit(day(330), DEV, "fix: reformat everything", {"src/a.py": a, "src/b.py": b}))
    return tuple(commits)


@pytest.fixture(scope="module")
def setup(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    root = tmp_path_factory.mktemp("forensics")
    scratch = root / "scratch"
    scratch.mkdir()
    git = CliGit(tool_runner((root,), scratch), build_repo(RepoSpec("erosion", history()), root))
    head = git.resolve("main")
    records = list(git.log(head, LogSpec()))
    log = CommitLog(
        head_sha=head,
        commits=tuple(
            CommitRecord(
                sha=r.meta.sha,
                parents=r.meta.parents,
                author_id=author_id(r.meta.author_email),
                author_date=r.meta.author_date,
                committer_date=r.meta.committer_date,
                subject=r.meta.subject,
                files=tuple(FileChange(path=f.path, added=f.added, deleted=f.deleted) for f in r.files),
                is_bot="[bot]" in r.meta.author_name,
                is_mass_change="reformat" in r.meta.subject,
                is_bugfix=r.meta.subject.startswith("fix") and "[bot]" not in r.meta.author_name,
            )
            for r in records
        ),
    )
    shas = {r.meta.subject: r.meta.sha for r in records}
    merge = git.merged_by(head, shas["b uses a"])
    assert merge is not None
    return {"git": git, "head": head, "log": log, "shas": shas, "merge": merge}


def cycle(fp: str, modules: list[str], sha: str, lines: list[tuple[str, int]]) -> Finding:
    spans = [CodeSpan(path=p, start_line=n, end_line=n, commit_sha=sha) for p, n in lines]
    return Finding(
        fingerprint=fp,
        rule_id="ARCH-001",
        module_id="be-11",
        title="Cycle",
        summary="",
        dimension=Dimension.MODULARITY,
        category="architecture",
        severity=Severity.HIGH,
        confidence=1.0,
        entity_ids=tuple(f"module:{m}" for m in modules),
        primary_span=spans[0],
        occurrences=tuple(spans[1:]),
        facts=(),
    )


def context(s: dict[str, object], *, git: bool = True) -> ForensicsContext:
    shas = s["shas"]
    log = s["log"]
    assert isinstance(shas, dict) and isinstance(log, CommitLog)
    first, merge, grown, head = (
        shas["Initial modules"],
        str(s["merge"]),
        shas["c joins the cycle"],
        str(s["head"]),
    )
    small = cycle("00000000000000a1", ["a", "b"], merge, [("src/a.py", 2), ("src/b.py", 2)])
    big_lines = [("src/a.py", 2), ("src/b.py", 2), ("src/b.py", 3), ("src/c.py", 1)]
    at = {
        first: FindingList(findings=()),
        merge: FindingList(findings=(small,)),
        grown: FindingList(findings=(cycle("00000000000000b2", ["a", "b", "c"], grown, big_lines),)),
        head: FindingList(findings=(cycle("00000000000000b2", ["a", "b", "c"], head, big_lines),)),
    }
    snapshots = (
        SnapshotRef(sha=first, date=START),
        SnapshotRef(sha=merge, date=START + timedelta(days=32)),
        SnapshotRef(sha=grown, date=START + timedelta(days=150)),
        SnapshotRef(sha=head, date=START + timedelta(days=330), is_head=True),
    )
    current = at[head].findings[0]

    def finding_at(sha: str) -> Finding | bool | None:
        stored = at.get(sha)
        return (
            None
            if stored is None
            else next((f for f in stored.findings if f.fingerprint == current.fingerprint), False)
        )

    origin = OriginContext(
        finding=current,
        step_id="analyze.cycles",
        snapshots=snapshots,
        finding_at=finding_at,
        commits=log,
        git=s["git"] if git else None,  # type: ignore[arg-type]
        links=RepoLinkProvider({"": RepoLocation("github.com", "acme", "shop")}),
    )
    return ForensicsContext(
        origin=origin,
        current_form=trace(origin),
        kind="module_cycle",
        findings_at=at.get,
        graph=None,
        partition=None,
        inventory=None,
        index=HistoryIndex.build(log, ["src/a.py", "src/b.py", "src/c.py"]),
    )


def test_lineage_current_form_growth_and_boundary_fixes(
    setup: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    shas = setup["shas"]
    assert isinstance(shas, dict)
    sides = (("src/a.py",), ("src/b.py",), ("src/c.py",))
    monkeypatch.setattr("app.forensics.object_sides", lambda ctx: sides)
    [obj] = finish([draft(context(setup))])
    assert obj.current_form.commit is not None and obj.current_form.commit.sha == shas["c joins the cycle"]
    assert obj.lineage is not None and obj.lineage.commit is not None
    assert obj.lineage.commit.sha == shas["b uses a"]
    assert obj.lineage.pr is not None and obj.lineage.pr.number == 12
    assert [(g.nodes_before, g.nodes_after) for g in obj.growth] == [(2, 3)]
    assert obj.growth[0].snapshot.sha == shas["c joins the cycle"]
    assert obj.cost is not None
    assert (obj.cost.boundary_fixes_after, obj.cost.fixes_after) == (12, 15)
    assert obj.cost.control_files == 0 and obj.cost.rr_control is None
    assert {f.commit.sha for f in obj.fixes} == {
        sha
        for subject, sha in shas.items()
        if subject.startswith("fix: ") and "bump" not in subject and "reformat" not in subject
    }
    assert sum(f.boundary for f in obj.fixes) == 12
    assert obj.claim in ("moderate", "descriptive")
    assert obj.claim_params["n"] == 12 and obj.claim_params["year"] == 2023
    assert finish([draft(context(setup))]) == [obj]  # deterministic


def test_without_mirror_there_is_no_cost(setup: dict[str, object], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.forensics.object_sides", lambda ctx: (("src/a.py",), ("src/b.py",)))
    [obj] = finish([draft(context(setup, git=False))])
    assert obj.current_form.status == "window"
    assert "mirror_missing" in obj.current_form.notes
    assert obj.cost is None and obj.claim == "unknown"
    assert "date" in obj.claim_params
