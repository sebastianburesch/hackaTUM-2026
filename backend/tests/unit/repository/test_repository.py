from dataclasses import replace

import pytest

from app.adapters.git.cli_git import CliGit
from app.domain.ids import author_id
from app.domain.models.history import AuthorTable, CommitLog, RepoHead
from app.domain.models.inventory import FileClass, FileInventory, RepoProfile
from app.domain.models.timeline import SnapshotList
from app.pipeline.step import PipelineStep
from app.steps.repository.history import Fetch, History, Identities, Snapshots
from app.steps.repository.inventory import Inventory
from app.steps.repository.profile import Profile
from tests.fixtures.fixture_facts import tool_runner
from tests.fixtures.make_repos import build_repo
from tests.fixtures.repos import history_hotspot, layered_java, malicious
from tests.support import make_context, utc


@pytest.fixture(scope="module")
def git_factory(tmp_path_factory):
    root = tmp_path_factory.mktemp("repository-fixtures")
    scratch = root / "scratch"
    scratch.mkdir()
    tools = tool_runner((root,), scratch)
    return {
        spec.name: CliGit(tools, build_repo(spec, root))
        for spec in (history_hotspot.SPEC, layered_java.SPEC, malicious.SPEC)
    }


def run_step(step: PipelineStep, git: CliGit, tmp_path, **inputs):
    ctx = make_context(step, tmp=tmp_path, extra_inputs=inputs)
    sha = git.resolve("HEAD")
    ctx = replace(
        ctx,
        git=git,
        analysis=replace(ctx.analysis, head_sha=sha),
        snapshot=ctx.snapshot.model_copy(update={"sha": sha}),
    )
    return step.run(ctx, step.Params()).artifacts


@pytest.fixture
def history_head(git_factory, tmp_path):
    git = git_factory["history-hotspot"]
    return run_step(Fetch(), git, tmp_path)["repo.head"]


@pytest.fixture
def commit_log(git_factory, tmp_path, history_head):
    return run_step(History(), git_factory["history-hotspot"], tmp_path, **{"repo.head": history_head})[
        "history.commits"
    ]


def test_fetch_reads_the_pinned_commit_and_first_commit(git_factory, history_head):
    assert isinstance(history_head, RepoHead)
    assert history_head.sha == git_factory["history-hotspot"].resolve("HEAD")
    assert history_head.commit_count == len(history_hotspot.SPEC.commits)
    assert history_head.first_commit_date == history_hotspot.START


def test_snapshots_include_last_first_parent_before_cutoff(git_factory, history_head, tmp_path):
    git = git_factory["history-hotspot"]
    result = run_step(Snapshots(), git, tmp_path, **{"repo.head": history_head})["repo.snapshots"]
    assert isinstance(result, SnapshotList)
    cutoff = next(s for s in result.snapshots if "cutoff" in s.markers)
    assert cutoff.sha == git.first_parent_before(history_head.sha, utc(2025, 3, 1))
    assert cutoff.date < utc(2025, 3, 1)
    assert result.head.sha == history_head.sha


def test_history_marks_mass_changes_bots_and_bugfixes(commit_log):
    assert isinstance(commit_log, CommitLog)
    assert len(commit_log.commits) == len(history_hotspot.SPEC.commits)
    assert sum(commit.is_mass_change for commit in commit_log.commits) == 1
    assert sum(commit.is_bot for commit in commit_log.commits) == 1
    assert any(commit.is_bugfix for commit in commit_log.commits)
    assert "@anthropic.com" not in commit_log.model_dump_json()


def test_identities_use_pseudonyms(git_factory, commit_log, tmp_path):
    result = run_step(
        Identities(), git_factory["history-hotspot"], tmp_path, **{"history.commits": commit_log}
    )["history.authors"]
    assert isinstance(result, AuthorTable)
    finn = next(author for author in result.authors if author.id == author_id("finn"))
    assert finn.display_name == "Finn Core"
    assert sum(author.commits for author in result.authors) == len(commit_log.commits)


def test_inventory_does_not_follow_symlinks_or_gitlinks(git_factory, tmp_path):
    result = run_step(Inventory(), git_factory["malicious"], tmp_path)["inventory.files"]
    assert isinstance(result, FileInventory)
    assert result.by_path()["link_passwd"].reasons == ("symlink",)
    assert "evil" not in result.by_path()
    assert result.by_path()["package.json"].file_class == FileClass.CONFIG


def test_profile_recognizes_layered_java(git_factory, tmp_path):
    result = run_step(Profile(), git_factory["layered-java"], tmp_path)["repo.profile"]
    assert isinstance(result, RepoProfile)
    assert any(entry.language == "java" and entry.files > 0 for entry in result.languages)
    assert result.build_systems == ("maven",)
    assert "src/main/java" in {subsystem.root for subsystem in result.subsystems}


def test_cutoff_excludes_commit_at_midnight(tmp_path):
    from tests.fixtures.repo_spec import Author, Commit, RepoSpec

    author = Author("Fixture", "fixture@example.com")
    spec = RepoSpec(
        name="cutoff-midnight",
        commits=(
            Commit("2025-02-28T23:59:59+00:00", author, "before cutoff", {"README.md": "before\n"}),
            Commit("2025-03-01T00:00:00+00:00", author, "cutoff exact", {"README.md": "after\n"}),
        ),
    )
    scratch = tmp_path / "git-scratch"
    scratch.mkdir()
    git = CliGit(tool_runner((tmp_path,), scratch), build_repo(spec, tmp_path))
    head = run_step(Fetch(), git, tmp_path)["repo.head"]
    result = run_step(Snapshots(), git, tmp_path, **{"repo.head": head})["repo.snapshots"]
    assert isinstance(result, SnapshotList)
    cutoff = next(snapshot for snapshot in result.snapshots if "cutoff" in snapshot.markers)
    assert cutoff.date < utc(2025, 3, 1)
    assert cutoff.sha != result.head.sha
