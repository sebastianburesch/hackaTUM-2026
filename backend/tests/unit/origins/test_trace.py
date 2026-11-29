"""Finding origins against a real git history (CCR-0141): merge PR, squash PR, ignored reformat, secret, no mirror.

History of the fixture repo (one side branch merged with ``--no-ff``):
1. initial code · 2. a → b import · 3. (branch ``feature``) b → a import · 4. ``Merge pull request #12 …`` ·
5. hard-coded secret · 6. ``Add order export (#13)`` adds a long function · 7. reformat of that function (mass change,
listed in ``.git-blame-ignore-revs`` by commit 8).
"""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.adapters.git.cli_git import CliGit
from app.adapters.links.providers import RepoLinkProvider, RepoLocation
from app.domain.ids import author_id
from app.domain.models.common import CodeSpan, Dimension, Severity
from app.domain.models.findings import Finding
from app.domain.models.history import CommitLog, CommitRecord, FileChange
from app.domain.models.timeline import SnapshotRef
from app.origins import OriginContext, trace
from app.ports.git import LogSpec
from tests.fixtures.fixture_facts import tool_runner
from tests.fixtures.make_repos import build_repo
from tests.fixtures.repo_spec import Author, Commit, RepoSpec

DEV = Author("Dana Dev", "dana@example.com")
OPS = Author("Olli Ops", "olli@example.com")

ORDER_V1 = "def export(order):\n    return order\n"
LONG = "".join(f"    total = total + 'item{i}'\n" for i in range(12))
ORDER_V2 = ORDER_V1 + "\n\ndef export_all(orders):\n    total = ''\n" + LONG + "    return total\n"
ORDER_V3 = ORDER_V2.replace("'", '"')  # reformat: quotes only

BASE = (
    Commit(
        "2024-01-01T10:00:00+00:00",
        DEV,
        "Initial code",
        {"src/a.py": "import os\n", "src/b.py": "x = 1\n", "src/order.py": ORDER_V1},
    ),
    Commit("2024-02-01T10:00:00+00:00", DEV, "a uses b", {"src/a.py": "import os\nimport b\n"}),
    Commit("2024-03-01T10:00:00+00:00", OPS, "b uses a", {"src/b.py": "x = 1\nimport a\n"}, branch="feature"),
    Commit("2024-03-02T10:00:00+00:00", DEV, "Merge pull request #12 from dev/feature", {}, merge=True),
    Commit(
        "2024-04-01T10:00:00+00:00", OPS, "Add config", {"src/config.py": "API_KEY = 'sk_live_1234567890'\n"}
    ),
    Commit("2024-05-01T10:00:00+00:00", DEV, "Add order export (#13)", {"src/order.py": ORDER_V2}),
    Commit("2024-06-01T10:00:00+00:00", OPS, "style: reformat", {"src/order.py": ORDER_V3}),
)


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    root = tmp_path_factory.mktemp("origins")
    scratch = root / "scratch"
    scratch.mkdir()
    tools = tool_runner((root,), scratch)
    first = CliGit(tools, build_repo(RepoSpec("origins-probe", BASE), root))
    reformat = first.resolve("main")
    spec = RepoSpec(
        "origins",
        (
            *BASE,
            Commit(
                "2024-06-02T10:00:00+00:00",
                OPS,
                "Ignore reformat in blame",
                {".git-blame-ignore-revs": f"# style\n{reformat}\n"},
            ),
        ),
    )
    git = CliGit(tools, build_repo(spec, root))
    head = git.resolve("main")
    records = list(git.log(head, LogSpec()))
    shas = {r.meta.subject: r.meta.sha for r in records}
    merge = git.merged_by(head, shas["b uses a"])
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
                files=tuple(
                    FileChange(path=f.path, added=f.added, deleted=f.deleted, old_path=f.old_path)
                    for f in r.files
                ),
                is_mass_change=r.meta.subject.startswith("style:"),
            )
            for r in records
        ),
    )
    assert reformat == shas["style: reformat"]
    return {"git": git, "head": head, "log": log, "shas": shas, "merge": merge}


def finding(fp: str, sha: str, spans: list[tuple[str, int, int]]) -> Finding:
    code = [CodeSpan(path=p, start_line=s, end_line=e, commit_sha=sha) for p, s, e in spans]
    return Finding(
        fingerprint=fp,
        rule_id="RULE-1",
        module_id="be-11",
        title="t",
        summary="",
        dimension=Dimension.MODULARITY,
        category="architecture",
        severity=Severity.HIGH,
        confidence=1.0,
        entity_ids=("module:a",),
        primary_span=code[0],
        occurrences=tuple(code[1:]),
        facts=(),
    )


def snapshot(sha: str, day: int, month: int, *, head: bool = False) -> SnapshotRef:
    return SnapshotRef(sha=sha, date=datetime(2024, month, day, 10, tzinfo=UTC), is_head=head)


def context(repo: dict[str, object], f: Finding, step: str, **overrides: object) -> OriginContext:
    shas = repo["shas"]
    assert isinstance(shas, dict)
    snapshots = (
        snapshot(shas["a uses b"], 1, 2),
        snapshot(str(repo["merge"]), 2, 3),
        snapshot(str(repo["head"]), 2, 6, head=True),
    )
    base = OriginContext(
        finding=f,
        step_id=step,
        snapshots=snapshots,
        finding_at=lambda sha: False,
        commits=repo["log"],  # type: ignore[arg-type]
        git=repo["git"],  # type: ignore[arg-type]
        links=RepoLinkProvider({"": RepoLocation("github.com", "acme", "shop")}),
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


def cycle_context(repo: dict[str, object], **overrides: object) -> OriginContext:
    shas = repo["shas"]
    assert isinstance(shas, dict)
    spans = [("src/a.py", 2, 2), ("src/b.py", 2, 2)]
    at = {
        shas["a uses b"]: False,
        str(repo["merge"]): finding("00000000000000c1", str(repo["merge"]), spans),
        str(repo["head"]): finding("00000000000000c1", str(repo["head"]), spans),
    }
    return context(repo, at[str(repo["head"])], "analyze.cycles", finding_at=at.get, **overrides)  # type: ignore[arg-type]


def test_cycle_is_born_in_the_feature_commit_and_merged_through_pr_12(repo: dict[str, object]) -> None:
    shas = repo["shas"]
    assert isinstance(shas, dict)
    origin = trace(cycle_context(repo))
    assert origin.status == "exact"
    assert origin.method == "snapshot_blame"
    assert origin.confidence == "high"
    assert origin.commit is not None and origin.commit.sha == shas["b uses a"]
    assert origin.commit.author_id == author_id("olli@example.com")
    assert "@" not in origin.model_dump_json()
    assert origin.merge_commit is not None and origin.merge_commit.sha == repo["merge"]
    assert origin.pr is not None and origin.pr.number == 12
    assert origin.pr.url == "https://github.com/acme/shop/pull/12"
    assert origin.window is not None and origin.window[0] is not None
    assert origin.window[0].sha == shas["a uses b"]
    assert trace(cycle_context(repo)) == origin  # deterministic


def test_long_function_skips_the_ignored_reformat(repo: dict[str, object]) -> None:
    shas = repo["shas"]
    assert isinstance(shas, dict)
    lines = ORDER_V3.splitlines()
    start = lines.index("def export_all(orders):") + 1
    f = finding("00000000000000f2", str(repo["head"]), [("src/order.py", start, len(lines))])
    origin = trace(context(repo, f, "analyze.complexity_findings"))
    assert origin.status == "exact"
    assert origin.commit is not None and origin.commit.sha == shas["Add order export (#13)"]
    assert origin.pr is not None and origin.pr.number == 13
    assert origin.merge_commit is not None and origin.merge_commit.sha == origin.commit.sha
    assert origin.notes == ("last_worsened",)
    assert origin.confidence == "medium"


def test_old_line_is_never_attributed_to_a_later_commit(repo: dict[str, object]) -> None:
    shas = repo["shas"]
    assert isinstance(shas, dict)
    f = finding("00000000000000a3", str(repo["head"]), [("src/b.py", 1, 1)])
    origin = trace(context(repo, f, "analyze.dead_code"))
    assert origin.status in ("exact", "predates_history")
    if origin.commit is not None:
        assert origin.commit.sha == shas["Initial code"]


def test_secret_uses_the_commit_reported_by_the_tool(repo: dict[str, object]) -> None:
    shas = repo["shas"]
    assert isinstance(shas, dict)
    f = finding("00000000000000b4", shas["Add config"], [("src/config.py", 1, 1)])
    origin = trace(context(repo, f, "analyze.security.secrets"))
    assert (origin.status, origin.method, origin.confidence) == ("exact", "tool", "high")
    assert origin.commit is not None and origin.commit.sha == shas["Add config"]


def test_history_derived_findings_have_no_birth(repo: dict[str, object]) -> None:
    f = finding("00000000000000d5", str(repo["head"]), [("src/order.py", 1, 1)])
    origin = trace(context(repo, f, "analyze.hotspots"))
    assert origin.status == "not_applicable"
    assert origin.notes == ("history_derived",)
    assert origin.commit is None


def test_without_mirror_only_the_snapshot_window_remains(repo: dict[str, object]) -> None:
    shas = repo["shas"]
    assert isinstance(shas, dict)
    origin = trace(cycle_context(repo, git=None))
    assert origin.status == "window"
    assert "mirror_missing" in origin.notes
    assert [c.sha for c in origin.candidates] == [shas["b uses a"]]
    head_finding = finding("00000000000000e6", str(repo["head"]), [("src/b.py", 1, 1)])
    head = trace(context(repo, head_finding, "analyze.dead_code", git=None))
    assert head.status == "unknown"
    assert head.notes == ("mirror_missing",)
