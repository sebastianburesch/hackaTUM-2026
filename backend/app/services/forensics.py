"""Erosion forensics on request (CCR-0142), next to ``OriginService`` and ``CompareService``.

Nothing is enqueued and nothing is persisted. Reuses ``OriginService`` for the trace inputs and the current-shape
certificates (shared cache with the finding drawer). Reports are cached in-process per analysis."""

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from threading import Lock

from app.domain.models.findings import Finding, FindingList
from app.domain.models.forensics import ErosionObject, ErosionReport
from app.domain.models.graph import CodeGraph, ModulePartition
from app.domain.models.history import CommitLog
from app.domain.models.inventory import FileInventory
from app.forensics import ForensicsContext, draft, finish
from app.forensics.claims import headline
from app.forensics.cost import HistoryIndex
from app.forensics.objects import RULES, kind_of, select
from app.forensics.sides import sides as sides_of
from app.pipeline.artifacts import StoredAnalysisReader
from app.ports.artifacts import ArtifactStore
from app.ports.metadata import AnalysisRecord, ArtifactIndex, FindingFilter, FindingRepository, NotFound
from app.services.analyses import ValidationFailed
from app.services.origins import OriginService
from app.services.reads import head_snapshot_of

CACHE_SIZE = 32
PAGE = 200


class ForensicsService:
    def __init__(
        self, origins: OriginService, index: ArtifactIndex, store: ArtifactStore, findings: FindingRepository
    ) -> None:
        self._origins = origins
        self._index = index
        self._store = store
        self._findings = findings
        self._reports: OrderedDict[str, ErosionReport] = OrderedDict()
        self._lock = Lock()

    def report(self, analysis: AnalysisRecord) -> ErosionReport:
        self._require_repo(analysis)
        with self._lock:
            if analysis.id in self._reports:
                self._reports.move_to_end(analysis.id)
                return self._reports[analysis.id]
        erosion = self._erosion_findings(analysis)
        selected, skipped = select(erosion)
        shared = _Shared(self, analysis, erosion)
        contexts = [shared.context(f) for f in selected]
        excluded = shared.excluded()
        objects = finish([draft(replace(c, excluded=excluded)) for c in contexts])
        result = ErosionReport(
            objects=tuple(objects),
            headline=headline(objects),
            skipped=skipped,
            mirror_missing=any("mirror_missing" in o.current_form.notes for o in objects),
        )
        with self._lock:
            self._reports[analysis.id] = result
            while len(self._reports) > CACHE_SIZE:
                self._reports.popitem(last=False)
        return result

    def object(self, analysis: AnalysisRecord, fingerprint: str) -> ErosionObject:
        self._require_repo(analysis)
        found = self._findings.get(analysis.id, fingerprint)
        if found is None:
            raise NotFound(f"finding {fingerprint}")
        if kind_of(found[1].rule_id) is None:
            raise ValidationFailed(f"{found[1].rule_id} is not an erosion rule", "fingerprint")
        cached = self.report(analysis)
        hit = next((o for o in cached.objects if o.fingerprint == fingerprint), None)
        if hit is not None:
            return hit
        shared = _Shared(self, analysis, self._erosion_findings(analysis))
        return finish([draft(replace(shared.context(found[1]), excluded=shared.excluded()))])[0]

    def _require_repo(self, analysis: AnalysisRecord) -> None:
        if analysis.kind != "repo":
            raise ValidationFailed("erosion forensics are available for repository analyses", "analysisId")

    def _erosion_findings(self, analysis: AnalysisRecord) -> list[Finding]:
        result: list[Finding] = []
        for rule in sorted(RULES):
            cursor: str | None = None
            while True:
                page = self._findings.query(analysis.id, FindingFilter(rule=rule), cursor, PAGE)
                result.extend(f for _, f in page.items)
                cursor = page.next_cursor
                if not cursor:
                    break
        return result


class _Shared:
    """Per-request inputs shared by all objects of one analysis (artefacts and the history pass are read once)."""

    def __init__(self, service: ForensicsService, analysis: AnalysisRecord, erosion: list[Finding]) -> None:
        self.service = service
        self.analysis = analysis
        self.erosion = erosion
        self.reader = StoredAnalysisReader(
            service._index, service._store, analysis.id, head_snapshot_of(analysis)
        )
        self.graph = self.reader.maybe("model.graph", CodeGraph)
        self.partition = self.reader.maybe("model.modules", ModulePartition)
        self.inventory = self.reader.maybe("inventory.files", FileInventory)
        self._index: HistoryIndex | None = None
        self._step_findings: dict[tuple[str, str], FindingList | None] = {}

    def index(self, commits: CommitLog | None) -> HistoryIndex:
        if self._index is None:
            paths = {f.path for f in self.inventory.files} if self.inventory else set()
            self._index = HistoryIndex.build(commits, paths)
        return self._index

    def findings_at(self, step_id: str) -> Callable[[str], FindingList | None]:
        def lookup(sha: str) -> FindingList | None:
            key = (step_id, sha)
            if key not in self._step_findings:
                self._step_findings[key] = self.reader.at(sha).maybe(f"findings/{step_id}", FindingList)
            return self._step_findings[key]

        return lookup

    def context(self, finding: Finding) -> ForensicsContext:
        step_id, kind = RULES[finding.rule_id]
        origin = self.service._origins.context_for(self.analysis, finding.fingerprint)
        ctx = ForensicsContext(
            origin=origin,
            current_form=self.service._origins.origin(self.analysis, finding.fingerprint),
            kind=kind,
            findings_at=self.findings_at(origin.step_id or step_id),
            graph=self.graph,
            partition=self.partition,
            inventory=self.inventory,
            index=self.index(origin.commits),
        )
        return ctx

    def excluded(self) -> frozenset[str]:
        """Files of every erosion finding of the analysis (not only the selected ones); no trace needed."""
        return frozenset(
            path
            for f in self.erosion
            for side in sides_of(f, RULES[f.rule_id][1], self.graph, self.partition)
            for path in side
        )
