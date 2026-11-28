"""BE-14 test helpers: the ``history-hotspot`` fixture repo (Abschnitt 18.1) as a real bare repository, its commit
log as ``history.commits`` and a step context with exactly the given inputs."""

import dataclasses
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.adapters.filesystem.cas import FilesystemArtifactStore
from app.adapters.git.cli_git import CliGit
from app.adapters.memory.metadata import memory_metadata
from app.contracts.artifacts import producer_of
from app.domain.determinism import HeadClock
from app.domain.ids import author_id, file_id
from app.domain.models.history import CommitLog, CommitRecord, FileChange, Trailer
from app.domain.models.parse import LocEntry, LocTable
from app.pipeline.artifacts import RunArtifacts, ScopedReader
from app.pipeline.context import StepContext
from app.pipeline.step import PipelineStep
from app.ports.git import LogSpec
from tests.fixtures.fixture_facts import tool_runner
from tests.fixtures.make_repos import build_repo
from tests.fixtures.repos.history_hotspot import SPEC
from tests.support import make_context


@dataclasses.dataclass(frozen=True)
class HistoryRepo:
    git: CliGit
    head: str
    head_date: datetime
    log: CommitLog
    loc: LocTable


@pytest.fixture(scope="session")
def history_repo(tmp_path_factory: pytest.TempPathFactory) -> HistoryRepo:
    root = tmp_path_factory.mktemp("history-hotspot")
    git_dir = build_repo(SPEC, root)
    scratch = root / "scratch"
    scratch.mkdir()
    git = CliGit(tool_runner((root, scratch), scratch), git_dir)
    head = git.resolve("HEAD")
    commits = []
    for raw in git.log(head, LogSpec(no_merges=True)):
        meta = raw.meta
        files = tuple(
            FileChange(path=f.path, added=f.added, deleted=f.deleted, old_path=f.old_path) for f in raw.files
        )
        commits.append(
            CommitRecord(
                sha=meta.sha,
                parents=meta.parents,
                author_id=author_id(meta.author_email),
                author_date=meta.author_date,
                committer_date=meta.committer_date,
                subject=meta.subject,
                trailers=tuple(Trailer(key=t.key, value=t.value) for t in meta.trailers),
                files=files,
                is_bot="[bot]" in meta.author_name,
                is_mass_change=len(files) > 100,
                is_bugfix=meta.subject.startswith("fix"),
            )
        )
    loc = []
    for entry in git.ls_tree(head):
        text = git.read_blob(entry.blob, 1 << 20).decode()
        lines = text.splitlines()
        blank = sum(1 for line in lines if not line.strip())
        loc.append(
            LocEntry(path=entry.path, language="python", code=len(lines) - blank, comment=0, blank=blank)
        )
    return HistoryRepo(
        git,
        head,
        commits[0].committer_date,
        CommitLog(head_sha=head, commits=tuple(commits)),
        LocTable(files=tuple(loc)),
    )


def context(
    step: PipelineStep,
    inputs: Mapping[str, BaseModel],
    tmp: Path,
    *,
    head_date: datetime,
    git: CliGit | None = None,
) -> StepContext:
    """A step context whose reader contains exactly ``inputs`` (no layered-java fixtures leak in)."""
    base = make_context(step, "layered-java", tmp=tmp / "base")
    sha = base.analysis.head_sha
    artifacts = RunArtifacts(
        "fixture", "repo", FilesystemArtifactStore(tmp / "own"), memory_metadata().artifacts
    )
    artifacts.add_snapshot(sha)
    for key, model in inputs.items():
        artifacts.write(sha, key, model, producer_of(key, "repo"))
    declared = tuple(step.requires) + tuple(step.optional_requires)
    reader = ScopedReader(artifacts, sha, declared, tuple(step.snapshot_requires), step.id)
    return dataclasses.replace(base, inputs=reader, git=git, clock=HeadClock(head_date))


ENGINE = file_id("src/core/engine.py")
CONFIG = file_id("src/core/config.py")
SETTINGS = file_id("src/ui/settings.py")
