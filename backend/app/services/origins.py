"""Finding origins on request (CCR-0141), shared shape with ``CompareService``.

Nothing is enqueued and nothing is persisted: the origin is a projection of stored snapshot artefacts,
``history.commits`` and – while the mirror exists – ``git blame`` on the finding's own lines. Cached in-process per
(analysis, fingerprint) because analyses are immutable."""

from collections import OrderedDict
from collections.abc import Callable
from threading import Lock

from app.domain.models.findings import Finding, FindingList
from app.domain.models.history import CommitLog
from app.domain.models.origins import FindingOrigin
from app.domain.models.timeline import SnapshotList, SnapshotRef
from app.origins import OriginContext, trace
from app.pipeline.artifacts import StoredAnalysisReader
from app.ports.artifacts import ArtifactStore
from app.ports.git import GitPort
from app.ports.metadata import AnalysisRecord, ArtifactIndex, FindingRepository, NotFound
from app.ports.services import LinkProvider
from app.services.analyses import ValidationFailed
from app.services.reads import head_snapshot_of

CACHE_SIZE = 256


class OriginService:
    def __init__(
        self,
        index: ArtifactIndex,
        store: ArtifactStore,
        findings: FindingRepository,
        git_for: Callable[[AnalysisRecord], GitPort | None],
        links_for: Callable[[AnalysisRecord], LinkProvider],
    ) -> None:
        self._index = index
        self._store = store
        self._findings = findings
        self._git_for = git_for
        self._links_for = links_for
        self._cache: OrderedDict[tuple[str, str], FindingOrigin] = OrderedDict()
        self._lock = Lock()

    def context_for(self, analysis: AnalysisRecord, fingerprint: str) -> OriginContext:
        """The trace inputs of one finding (shared with the erosion forensics, CCR-0142)."""
        if analysis.kind != "repo":
            raise ValidationFailed("finding origins are available for repository analyses", "analysisId")
        found = self._findings.get(analysis.id, fingerprint)
        if found is None:
            raise NotFound(f"finding {fingerprint}")
        _, finding = found
        reader = StoredAnalysisReader(self._index, self._store, analysis.id, head_snapshot_of(analysis))
        step_id = _producing_step(reader, fingerprint)
        commits = reader.maybe("history.commits", CommitLog)
        return OriginContext(
            finding=finding,
            step_id=step_id,
            snapshots=_snapshots(reader, commits),
            finding_at=_finding_lookup(reader, step_id, fingerprint),
            commits=commits,
            git=self._git_for(analysis),
            links=self._links_for(analysis),
        )

    def origin(self, analysis: AnalysisRecord, fingerprint: str) -> FindingOrigin:
        if analysis.kind != "repo":
            raise ValidationFailed("finding origins are available for repository analyses", "analysisId")
        key = (analysis.id, fingerprint)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        result = trace(self.context_for(analysis, fingerprint))
        with self._lock:
            self._cache[key] = result
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return result


def _producing_step(reader: StoredAnalysisReader, fingerprint: str) -> str | None:
    for key in reader.keys("findings/*"):
        stored = reader.maybe(key, FindingList)
        if stored is not None and any(f.fingerprint == fingerprint for f in stored.findings):
            return key.removeprefix("findings/")
    return None


def _snapshots(reader: StoredAnalysisReader, commits: CommitLog | None) -> tuple[SnapshotRef, ...]:
    """Analysed snapshots, oldest first; without a timeline at least HEAD (taken from the commit log)."""
    stored = reader.maybe("repo.snapshots", SnapshotList)
    if stored is not None:
        return stored.snapshots
    head = next((c for c in commits.commits if c.sha == commits.head_sha), None) if commits else None
    return (SnapshotRef(sha=head.sha, date=head.committer_date, is_head=True),) if head else ()


def _finding_lookup(
    reader: StoredAnalysisReader, step_id: str | None, fingerprint: str
) -> Callable[[str], Finding | bool | None]:
    cache: dict[str, Finding | bool | None] = {}

    def lookup(sha: str) -> Finding | bool | None:
        if sha not in cache:
            stored = reader.at(sha).maybe(f"findings/{step_id}", FindingList) if step_id else None
            cache[sha] = (
                None
                if stored is None
                else next((f for f in stored.findings if f.fingerprint == fingerprint), False)
            )
        return cache[sha]

    return lookup
