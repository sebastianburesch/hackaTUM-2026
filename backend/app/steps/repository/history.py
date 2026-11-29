"""Repository metadata and history derived from the backbone's prepared mirror."""

import math
import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import ClassVar

import yaml
from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.ids import author_id
from app.domain.models.history import (
    AuthorInfo,
    AuthorTable,
    CommitLog,
    CommitRecord,
    FileChange,
    RepoHead,
    Trailer,
)
from app.domain.models.timeline import SnapshotList, SnapshotMarker, SnapshotRef
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.git import CommitRecord as GitCommit
from app.ports.git import GitPort, LogSpec

FILTERS = Path(__file__).resolve().parents[3] / "rules" / "filters"
EMAIL = re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+@[\w-]+(?:\.[\w-]+)*")
BUGFIX = re.compile(r"\b(fix(e[sd])?|bug|defect|hotfix|regression|patch)\b", re.IGNORECASE)
FORMATTING = re.compile(r"\b(format(?:ting)?|reformat\w*|whitespace)\b|^style[(:]", re.IGNORECASE)


def git_for(ctx: StepContext) -> GitPort:
    if ctx.git is None:
        raise RuntimeError("Repository steps require the prepared Git mirror")
    return ctx.git


class RepositoryStep(PipelineStep):
    module_id = "be-01"
    stage = Stage.REPOSITORY
    analysis_kinds = frozenset({"repo"})
    version = "1.0.0"


@register_step
class Fetch(RepositoryStep):
    id = "repository.fetch"
    scope = Scope.HISTORY
    provides = ("repo.head",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        git = git_for(ctx)
        head = git.commit_meta(ctx.analysis.head_sha)
        first = head
        count = 0
        for record in git.log(head.sha, LogSpec(no_merges=False, numstat=False, renames=False)):
            count += 1
            if not record.meta.parents and (
                first.parents
                or (record.meta.committer_date, record.meta.sha) < (first.committer_date, first.sha)
            ):
                first = record.meta
        return StepResult(
            artifacts={
                "repo.head": RepoHead(
                    sha=head.sha,
                    committer_date=head.committer_date,
                    author_date=head.author_date,
                    first_commit_sha=first.sha,
                    first_commit_date=first.committer_date,
                    commit_count=count,
                )
            }
        )


class SnapshotParams(StepParams):
    max_snapshots: int = Field(default=28, ge=1)
    baseline_months: int = Field(default=12, ge=0)
    baseline_step_months: int = Field(default=3, ge=1)
    include_tags: bool = True
    pinned_dates: tuple[date, ...] = (date(2025, 3, 1),)


def month_start(value: datetime, offset: int) -> datetime:
    year, month = divmod(value.year * 12 + value.month - 1 + offset, 12)
    return datetime(year, month + 1, 1, tzinfo=UTC)


@register_step
class Snapshots(RepositoryStep):
    id = "repository.snapshots"
    version = "1.1.0"
    scope = Scope.HISTORY
    requires = ("repo.head",)
    provides = ("repo.snapshots",)
    Params: ClassVar[type[StepParams]] = SnapshotParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, SnapshotParams)
        git = git_for(ctx)
        head = ctx.inputs.get("repo.head", RepoHead)
        start = head.first_commit_date.astimezone(UTC)
        end = head.committer_date.astimezone(UTC)
        selected: dict[str, dict[SnapshotMarker, str | None]] = defaultdict(dict)
        selected[head.sha]["head"] = None
        dates = {head.sha: end}

        def add(
            when: datetime, marker: SnapshotMarker, label: str | None = None, *, inclusive: bool = False
        ) -> None:
            # Git's --before includes the matching second. Pinned dates are strictly before midnight.
            boundary = when if inclusive else when - timedelta(seconds=1)
            sha = git.first_parent_before(head.sha, boundary)
            if sha is None:
                return
            if sha not in dates:
                dates[sha] = git.commit_meta(sha).committer_date.astimezone(UTC)
            if dates[sha] <= end:
                selected[sha].setdefault(marker, label)

        fixed: set[datetime] = set()
        for day in sorted(params.pinned_dates):
            cutoff = datetime.combine(day, datetime.min.time(), tzinfo=UTC)
            add(cutoff, "cutoff", day.isoformat())
            fixed.add(cutoff)
            for offset in range(
                params.baseline_step_months, params.baseline_months + 1, params.baseline_step_months
            ):
                baseline = month_start(cutoff, -offset)
                fixed.add(baseline)
                add(baseline, "baseline", baseline.date().isoformat())
        if params.include_tags:
            for name, sha in sorted(git.tags()):
                tagged = git.commit_meta(sha).committer_date.astimezone(UTC)
                if start <= tagged <= end:
                    add(tagged, "tag", name, inclusive=True)

        span = (end.year - start.year) * 12 + end.month - start.month
        step = max(params.baseline_step_months, math.ceil((span + 1) / params.max_snapshots))
        for offset in range(step, span + 1, step):
            point = month_start(start, offset)
            if point <= end and all(abs(point - date) >= timedelta(days=step * 15) for date in fixed):
                add(point, "grid")
        keep = _cap(selected, dates, params.max_snapshots)
        snapshots = tuple(
            SnapshotRef(
                sha=sha,
                date=dates[sha],
                is_head=sha == head.sha,
                markers=tuple(markers),
                label=next((x for x in markers.values() if x), None),
            )
            for sha, markers in sorted(selected.items(), key=lambda x: (dates[x[0]], x[0] == head.sha, x[0]))
            if sha in keep
        )
        return StepResult(
            artifacts={
                "repo.snapshots": SnapshotList(
                    snapshots=snapshots,
                    strategy="adaptive_first_parent",
                    cutoff_date=min(params.pinned_dates).isoformat() if params.pinned_dates else None,
                )
            }
        )


PINNED_MARKERS = frozenset({"head", "cutoff", "baseline"})


def _cap(
    selected: dict[str, dict[SnapshotMarker, str | None]], dates: dict[str, datetime], limit: int
) -> set[str]:
    """At most ``limit`` historic snapshots besides HEAD. HEAD, the cutoff and the baselines always stay; grid points
    and tags fill the remaining budget evenly over time (a repository with hundreds of release tags would otherwise
    analyse every tag)."""
    pinned = {sha for sha, markers in selected.items() if PINNED_MARKERS & set(markers)}
    rest = sorted((sha for sha in selected if sha not in pinned), key=lambda sha: (dates[sha], sha))
    budget = max(0, limit + 1 - len(pinned))
    if len(rest) <= budget:
        return pinned | set(rest)
    if budget == 0:
        return pinned
    if budget == 1:
        return pinned | {rest[len(rest) // 2]}
    picks = {rest[round(i * (len(rest) - 1) / (budget - 1))] for i in range(budget)}
    return pinned | picks


def is_bot(name: str, bot_names: frozenset[str]) -> bool:
    lower = name.strip().casefold()
    return "[bot]" in lower or lower in bot_names


def is_mass_change(record: GitCommit, ignored: set[str]) -> bool:
    if record.meta.sha in ignored:
        return True
    if len(record.files) <= 100:
        return False
    added = sum(item.added or 0 for item in record.files)
    deleted = sum(item.deleted or 0 for item in record.files)
    return bool(FORMATTING.search(record.meta.subject)) or (
        max(added, deleted) > 0 and abs(added - deleted) <= 0.1 * max(added, deleted)
    )


@register_step
class History(RepositoryStep):
    id = "repository.history"
    scope = Scope.HISTORY
    requires = ("repo.head",)
    provides = ("history.commits",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        git = git_for(ctx)
        head = ctx.inputs.get("repo.head", RepoHead)
        ignore_data = git.show(head.sha, ".git-blame-ignore-revs") or b""
        ignored = {
            value
            for line in ignore_data.decode(errors="replace").splitlines()
            if (value := line.partition("#")[0].strip())
        }
        policy = yaml.safe_load((FILTERS / "bots.yaml").read_text())
        bots = frozenset(name.casefold() for name in policy["names"])
        commits = []
        for record in git.log(head.sha, LogSpec()):
            meta = record.meta
            bot = is_bot(meta.author_name, bots)
            commits.append(
                CommitRecord(
                    sha=meta.sha,
                    parents=meta.parents,
                    author_id=author_id(meta.author_email),
                    author_date=meta.author_date,
                    committer_date=meta.committer_date,
                    subject=EMAIL.sub("[redacted]", meta.subject),
                    trailers=tuple(
                        Trailer(key=EMAIL.sub("[redacted]", t.key), value=EMAIL.sub("[redacted]", t.value))
                        for t in meta.trailers
                    ),
                    files=tuple(
                        FileChange(path=f.path, old_path=f.old_path, added=f.added, deleted=f.deleted)
                        for f in record.files
                    ),
                    is_bot=bot,
                    is_mass_change=is_mass_change(record, ignored),
                    is_bugfix=not bot and bool(BUGFIX.search(meta.subject)),
                )
            )
        return StepResult(artifacts={"history.commits": CommitLog(head_sha=head.sha, commits=tuple(commits))})


@register_step
class Identities(RepositoryStep):
    id = "repository.identities"
    scope = Scope.HISTORY
    requires = ("history.commits",)
    provides = ("history.authors",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        history = ctx.inputs.get("history.commits", CommitLog)
        groups: dict[str, list[CommitRecord]] = defaultdict(list)
        for commit in history.commits:
            groups[commit.author_id].append(commit)
        names: dict[str, str] = {}
        for record in git_for(ctx).log(history.head_sha, LogSpec(numstat=False, renames=False)):
            meta = record.meta
            identity = author_id(meta.author_email)
            names.setdefault(identity, EMAIL.sub("", meta.author_name).strip(" <>@") or identity)
        authors = tuple(
            AuthorInfo(
                id=identity,
                display_name=names.get(identity, identity).replace("@", ""),
                first_commit=min(c.author_date for c in commits),
                last_commit=max(c.author_date for c in commits),
                commits=len(commits),
                is_bot=any(c.is_bot for c in commits),
            )
            for identity, commits in sorted(groups.items())
        )
        return StepResult(artifacts={"history.authors": AuthorTable(authors=authors)})
