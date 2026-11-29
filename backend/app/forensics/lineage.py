"""Lineage of an erosion: earlier shapes of the same erosion (a cycle that later grew, a violation that spread).

``lineage_lookup`` replaces ``OriginContext.finding_at``: per snapshot it returns the finding with the same
fingerprint or, failing that, a *predecessor* – a finding of the same rule whose nodes are a subset of the current
ones (cycles: at least two shared nodes). ``trace`` then blames the predecessor's own lines at the right commit.
"""

from collections.abc import Callable, Sequence
from itertools import pairwise

from app.domain.models.findings import Finding, FindingList
from app.domain.models.forensics import ErosionKind, GrowthStep
from app.domain.models.history import CommitLog
from app.domain.models.origins import OriginCommit
from app.domain.models.timeline import SnapshotRef
from app.forensics.objects import nodes_of
from app.ports.services import LinkProvider

Lookup = Callable[[str], Finding | bool | None]


def predecessor(current: Finding, kind: ErosionKind, candidates: Sequence[Finding]) -> Finding | None:
    """Largest overlap first, then the smallest fingerprint (deterministic)."""
    nodes = set(nodes_of(current, kind))
    minimum = 2 if kind in ("module_cycle", "file_cycle") else 1
    best: tuple[int, str, Finding] | None = None
    for candidate in candidates:
        if candidate.rule_id != current.rule_id:
            continue
        theirs = set(nodes_of(candidate, kind))
        shared = len(theirs & nodes)
        if theirs <= nodes and shared >= minimum:
            key = (-shared, candidate.fingerprint, candidate)
            if best is None or key[:2] < best[:2]:
                best = key
    return best[2] if best else None


def lineage_lookup(
    current: Finding, kind: ErosionKind, findings_at: Callable[[str], FindingList | None]
) -> Lookup:
    cache: dict[str, Finding | bool | None] = {}

    def lookup(sha: str) -> Finding | bool | None:
        if sha not in cache:
            stored = findings_at(sha)
            if stored is None:
                cache[sha] = None
            else:
                same = next((f for f in stored.findings if f.fingerprint == current.fingerprint), None)
                cache[sha] = same or predecessor(current, kind, stored.findings) or False
        return cache[sha]

    return lookup


def growth(
    snapshots: Sequence[SnapshotRef],
    lookup: Lookup,
    kind: ErosionKind,
    commits: CommitLog | None,
    links: LinkProvider,
) -> tuple[GrowthStep, ...]:
    """Snapshot transitions inside the unbroken run that ends at HEAD where the shape (fingerprint) changed."""
    run: list[tuple[SnapshotRef, Finding]] = []
    for snapshot in reversed(snapshots):
        found = lookup(snapshot.sha)
        if found is None or found is True:
            continue
        if not isinstance(found, Finding):
            break
        run.append((snapshot, found))
    run.reverse()
    records = {c.sha: c for c in commits.commits} if commits else {}
    steps = []
    for (_, before), (snapshot, after) in pairwise(run):
        if before.fingerprint == after.fingerprint:
            continue
        record = records.get(snapshot.sha)
        commit = OriginCommit(
            sha=snapshot.sha,
            date=record.committer_date if record else snapshot.date,
            author_id=record.author_id if record else "",
            subject=(record.subject if record else "")[:200],
            url=links.commit_url("", snapshot.sha),
        )
        steps.append(
            GrowthStep(
                snapshot=commit,
                nodes_before=len(nodes_of(before, kind)),
                nodes_after=len(nodes_of(after, kind)),
            )
        )
    return tuple(steps)
