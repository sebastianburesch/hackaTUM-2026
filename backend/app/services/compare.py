"""Comparison of two snapshots of one analysis (BE-26), shared by the API and the export worker.

Nothing is enqueued and nothing is persisted: the comparison is a projection of the stored snapshot artefacts and
takes about a second. Results are cached in-process per (analysis, base, head) because analyses are immutable."""

from collections import OrderedDict
from collections.abc import Callable
from threading import Lock

from app.comparison import ComparisonContext, compare, options
from app.domain.determinism import step_seed
from app.domain.models.comparison import CompareOptions, Comparison
from app.domain.models.rules import RuleCatalog
from app.domain.models.timeline import SnapshotList, SnapshotRef
from app.pipeline.artifacts import StoredAnalysisReader
from app.ports.artifacts import ArtifactStore
from app.ports.git import GitPort
from app.ports.metadata import AnalysisRecord, ArtifactIndex
from app.ports.services import LinkProvider
from app.services.analyses import ValidationFailed
from app.services.reads import head_snapshot_of

CACHE_SIZE = 64


class CompareService:
    def __init__(
        self,
        index: ArtifactIndex,
        store: ArtifactStore,
        rules: RuleCatalog,
        git_for: Callable[[AnalysisRecord], GitPort | None],
        links_for: Callable[[AnalysisRecord], LinkProvider],
    ) -> None:
        self._index = index
        self._store = store
        self._rules = rules
        self._git_for = git_for
        self._links_for = links_for
        self._cache: OrderedDict[tuple[str, str, str], Comparison] = OrderedDict()
        self._lock = Lock()

    def _reader(self, analysis: AnalysisRecord) -> StoredAnalysisReader:
        if analysis.kind != "repo":
            raise ValidationFailed("comparisons are available for repository analyses", "analysisId")
        return StoredAnalysisReader(self._index, self._store, analysis.id, head_snapshot_of(analysis))

    def options(self, analysis: AnalysisRecord) -> CompareOptions:
        return options(self._reader(analysis), analysis.id)

    def compare(self, analysis: AnalysisRecord, base_sha: str, head_sha: str) -> Comparison:
        key = (analysis.id, base_sha, head_sha)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        reader = self._reader(analysis)
        snapshots = reader.maybe("repo.snapshots", SnapshotList)
        by_sha: dict[str, SnapshotRef] = {s.sha: s for s in snapshots.snapshots} if snapshots else {}
        known = {s.sha for s in options(reader, analysis.id).snapshots}
        for which, sha in (("base", base_sha), ("head", head_sha)):
            if sha not in by_sha or sha not in known:
                raise ValidationFailed(f"{which} is not an analysed snapshot of this analysis", which)
        if base_sha == head_sha:
            raise ValidationFailed("base and head must be different commits", "head")
        result = compare(
            ComparisonContext(
                base=reader.at(base_sha),
                head=reader.at(head_sha),
                analysis_id=analysis.id,
                base_snapshot=by_sha[base_sha],
                head_snapshot=by_sha[head_sha],
                git=self._git_for(analysis),
                links=self._links_for(analysis),
                rules=self._rules,
                seed=step_seed(f"compare:{analysis.id}:{base_sha}:{head_sha}"),
            )
        )
        with self._lock:
            self._cache[key] = result
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return result
