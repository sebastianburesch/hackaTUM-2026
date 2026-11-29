"""Finding origins ("birth certificate", CCR-0141): when, in which commit and through which PR a finding appeared.

A pure projection of stored artefacts plus – while the mirror exists – ``git blame`` on the finding's own lines.
Runs on request (``services/origins.py``), never in the pipeline, and never invents a commit:

- ``classify`` – method per producing step (snapshot window + blame, blame at HEAD, tool, history-derived)
- ``window`` – first snapshot with the finding, last one without, candidate commits in between
- ``pinpoint`` – blame of the finding's spans, mass changes ignored
- ``pulls`` – PR number from the subject of the commit that brought the change into HEAD's line
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.domain.ids import author_id
from app.domain.models.findings import Finding
from app.domain.models.history import CommitLog, CommitRecord
from app.domain.models.origins import (
    FindingOrigin,
    OriginCommit,
    OriginConfidence,
    OriginMethod,
    OriginNote,
    OriginStatus,
    PullRef,
)
from app.domain.models.timeline import SnapshotRef
from app.origins.classify import kind_of
from app.origins.pinpoint import blamed_commits, ignore_revs
from app.origins.pulls import pr_number
from app.origins.window import Window, candidates, find_window, in_window
from app.ports.git import GitError, GitPort
from app.ports.services import LinkProvider

MAX_SHOWN_CANDIDATES = 5
SUBJECT_LIMIT = 200


@dataclass(frozen=True)
class OriginContext:
    finding: Finding
    """The finding as stored at HEAD."""
    step_id: str | None
    """Producing step (the ``findings/<step>`` at HEAD that contains it); ``None`` if not found."""
    snapshots: Sequence[SnapshotRef]
    """Oldest → newest, HEAD last."""
    finding_at: Callable[[str], Finding | bool | None]
    """Snapshot SHA → the finding, ``False`` if absent there, ``None`` if that snapshot stored no findings."""
    commits: CommitLog | None
    git: GitPort | None
    links: LinkProvider
    repo: str = ""


class _Commits:
    """SHA → ``OriginCommit`` from ``history.commits``, falling back to ``git show`` (merges, older commits)."""

    def __init__(self, ctx: OriginContext) -> None:
        self._ctx = ctx
        self.records: dict[str, CommitRecord] = {c.sha: c for c in ctx.commits.commits} if ctx.commits else {}
        self._cache: dict[str, OriginCommit | None] = {}
        self.parents: dict[str, tuple[str, ...]] = {}

    def get(self, sha: str, fallback_date: SnapshotRef | None = None) -> OriginCommit | None:
        if sha in self._cache:
            return self._cache[sha]
        record = self.records.get(sha)
        result: OriginCommit | None = None
        if record is not None:
            self.parents[sha] = record.parents
            result = self._make(sha, record.committer_date, record.author_id, record.subject)
        elif self._ctx.git is not None:
            try:
                meta = self._ctx.git.commit_meta(sha)
            except GitError:
                meta = None
            if meta is not None:
                self.parents[sha] = meta.parents
                result = self._make(sha, meta.committer_date, author_id(meta.author_email), meta.subject)
        if result is None and fallback_date is not None:
            result = self._make(sha, fallback_date.date, "", "")
        self._cache[sha] = result
        return result

    def _make(self, sha: str, date: datetime, author: str, subject: str) -> OriginCommit:
        return OriginCommit(
            sha=sha,
            date=date,
            author_id=author,
            subject=subject[:SUBJECT_LIMIT],
            url=self._ctx.links.commit_url(self._ctx.repo, sha),
        )

    def is_mass(self, sha: str) -> bool:
        record = self.records.get(sha)
        return bool(record and record.is_mass_change)


def _result(
    ctx: OriginContext,
    status: OriginStatus,
    *,
    method: OriginMethod | None = None,
    confidence: OriginConfidence | None = None,
    notes: set[OriginNote] | None = None,
    **fields: object,
) -> FindingOrigin:
    return FindingOrigin(
        fingerprint=ctx.finding.fingerprint,
        status=status,
        method=method,
        confidence=confidence,
        notes=tuple(sorted(notes or set())),
        **fields,  # type: ignore[arg-type]
    )


def _with_pr(
    ctx: OriginContext, book: _Commits, birth: OriginCommit, notes: set[OriginNote]
) -> dict[str, object]:
    """``merge_commit`` and ``pr`` for the birth commit."""
    merge = birth
    head = ctx.snapshots[-1].sha if ctx.snapshots else None
    if ctx.git is not None and head is not None:
        try:
            merged = ctx.git.merged_by(head, birth.sha)
        except (GitError, ValueError):
            merged = None
        if merged is not None:
            merge = book.get(merged) or birth
    number = pr_number(merge.subject)
    if number is None and len(book.parents.get(merge.sha, ())) > 1:
        notes.add("no_pr_in_subject")
    pr = PullRef(number=number, url=ctx.links.pull_request_url(ctx.repo, number)) if number else None
    return {"merge_commit": merge, "pr": pr}


def _newest(book: _Commits, shas: Sequence[str]) -> tuple[list[OriginCommit], bool]:
    """Blamed commits as ``OriginCommit`` newest first, non-mass preferred; flag = only mass changes fit."""
    commits = [c for c in (book.get(sha) for sha in shas) if c is not None]
    commits.sort(key=lambda c: (c.date, c.sha), reverse=True)
    regular = [c for c in commits if not book.is_mass(c.sha)]
    return (regular, False) if regular else (commits, bool(commits))


def trace(ctx: OriginContext) -> FindingOrigin:
    kind = kind_of(ctx.step_id) if ctx.step_id else None
    if kind == "history":
        return _result(ctx, "not_applicable", notes={"history_derived"})
    if kind is None or not ctx.snapshots:
        return _result(ctx, "unknown")
    book = _Commits(ctx)
    notes: set[OriginNote] = set()
    if kind == "tool":
        return _trace_tool(ctx, book, notes)
    if kind == "snapshot":
        return _trace_snapshot(ctx, book, notes)
    return _trace_head(ctx, book, notes, threshold=kind == "head_threshold")


def _trace_tool(ctx: OriginContext, book: _Commits, notes: set[OriginNote]) -> FindingOrigin:
    span = ctx.finding.primary_span
    birth = book.get(span.commit_sha) if span is not None else None
    if birth is None:
        return _result(ctx, "unknown", notes=notes)
    extra = _with_pr(ctx, book, birth, notes)
    return _result(ctx, "exact", method="tool", confidence="high", notes=notes, commit=birth, **extra)


def _ignore(ctx: OriginContext, book: _Commits) -> tuple[str, ...]:
    if ctx.git is None:
        return ()
    mass = (sha for sha, record in book.records.items() if record.is_mass_change)
    return ignore_revs(ctx.git, ctx.snapshots[-1].sha, mass, set(book.records))


def _trace_head(
    ctx: OriginContext, book: _Commits, notes: set[OriginNote], *, threshold: bool
) -> FindingOrigin:
    if threshold:
        notes.add("last_worsened")
    if ctx.git is None:
        notes.add("mirror_missing")
        notes.discard("last_worsened")
        return _result(ctx, "unknown", notes=notes)
    head = ctx.snapshots[-1].sha
    found, mass_only = _newest(book, blamed_commits(ctx.git, head, ctx.finding.all_spans, _ignore(ctx, book)))
    if not found:
        notes.discard("last_worsened")
        return _result(ctx, "predates_history", method="blame", notes=notes)
    birth = found[0]
    if mass_only:
        notes.add("mass_change_only")
    confidence: OriginConfidence = "low" if mass_only else "medium"
    extra = _with_pr(ctx, book, birth, notes)
    return _result(ctx, "exact", method="blame", confidence=confidence, notes=notes, commit=birth, **extra)


def _window_pair(book: _Commits, window: Window) -> tuple[OriginCommit | None, OriginCommit] | None:
    first = book.get(window.first_with.sha, window.first_with)
    if first is None:
        return None
    last = book.get(window.last_without.sha, window.last_without) if window.last_without else None
    return (last, first)


def _trace_snapshot(ctx: OriginContext, book: _Commits, notes: set[OriginNote]) -> FindingOrigin:
    window = find_window(ctx.snapshots, ctx.finding_at)
    if window is None:
        return _result(ctx, "unknown")
    if window.reintroduced:
        notes.add("reintroduced")
    spans = window.first_finding.all_spans
    fitting, renamed = candidates(ctx.commits, window, {s.path for s in spans})
    if renamed:
        notes.add("renamed_in_window")
    pair = _window_pair(book, window)

    birth: OriginCommit | None = None
    mass_only = False
    if ctx.git is None:
        notes.add("mirror_missing")
    else:
        blamed = blamed_commits(ctx.git, window.first_with.sha, spans, _ignore(ctx, book))
        if window.last_without is not None:
            blamed = [
                sha for sha in blamed if (r := book.records.get(sha)) is not None and in_window(r, window)
            ]
        found, mass_only = _newest(book, blamed)
        if len(found) > 1 and found[0].date == found[1].date:
            notes.add("multiple_candidates")
        elif found:
            birth = found[0]

    if birth is not None:
        if mass_only:
            notes.add("mass_change_only")
        bounded = window.last_without is not None
        confidence: OriginConfidence = "low" if mass_only or renamed else "high" if bounded else "medium"
        extra = _with_pr(ctx, book, birth, notes)
        return _result(
            ctx,
            "exact",
            method="snapshot_blame",
            confidence=confidence,
            notes=notes,
            commit=birth,
            window=pair,
            **extra,
        )
    if window.last_without is None:
        return _result(ctx, "predates_history", method="snapshot_window", notes=notes, window=pair)
    shown = [c for c in (book.get(r.sha) for r in fitting[:MAX_SHOWN_CANDIDATES]) if c is not None]
    if len(fitting) > 1:
        notes.add("multiple_candidates")
    return _result(
        ctx,
        "window",
        method="snapshot_window",
        confidence="low",
        notes=notes,
        window=pair,
        candidates=tuple(shown),
    )
