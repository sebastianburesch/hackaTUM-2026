"""Analysis read endpoints (Abschnitt 16.1). Thin wrappers over artifacts: filtering, pagination and search over
existing data only – the API computes nothing that is not an artifact (Abschnitt 16.2)."""

import asyncio
import json
from collections import Counter
from collections.abc import AsyncIterator

from fastapi import APIRouter, Query, Request, Response, status
from sse_starlette.sse import EventSourceResponse

from app.api.deps import BackendDep, artifact_response, require_succeeded
from app.api.dto import (
    AnalysisOut,
    AnalysisSummaryOut,
    EntityDetailOut,
    FileOut,
    FindingPageOut,
    JobAccepted,
    MeasureOut,
    MetricValuesOut,
    NeighbourOut,
    SearchHit,
    SearchOut,
    SnippetOut,
    StageProgress,
    SystemPartOut,
)
from app.api.problems import Problem
from app.bootstrap import Backend
from app.contracts.artifacts import Key, spec_for
from app.domain.models.common import BinaryArtifact
from app.domain.models.findings import FindingList
from app.domain.models.graph import CodeGraph
from app.domain.models.history import CoChangeTable
from app.domain.models.inventory import FileInventory
from app.domain.models.llm import LlmPreviewSet
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.timeline import TimelineSeriesSet
from app.domain.models.views import FindingDetail, MethodologyView, OverviewView, RuleSummary, SnippetView
from app.domain.models.visual import DsmView, GraphView, TreemapView, graph_view_key
from app.ports.metadata import AnalysisRecord, FindingFilter
from app.services.reads import head_snapshot_of

router = APIRouter(tags=["analyses"])

MAX_SNIPPET_LINES = 200
MAX_FILE_BYTES = 2 * 1024 * 1024
TERMINAL = ("succeeded", "failed", "cancelled")


def _analysis(backend: Backend, aid: str) -> AnalysisRecord:
    return backend.metadata.analyses.get(aid)


def _ready(backend: Backend, aid: str) -> AnalysisRecord:
    analysis = _analysis(backend, aid)
    require_succeeded(analysis)
    return analysis


def _view(request: Request, backend: Backend, analysis: AnalysisRecord, key: str) -> Response:
    try:
        spec = spec_for(key)
    except KeyError as exc:
        raise Problem(404, "Unknown view", f"{key!r} is not in the artifact catalog") from exc
    record = backend.artifacts.record(analysis, key)
    if record is None:
        raise Problem(404, "View not available", f"{key!r} was not produced for this analysis")
    if spec.type is BinaryArtifact:
        data, rec = backend.artifacts.raw(analysis, key)
        return Response(data, media_type=rec.media_type, headers={"ETag": f'"{rec.content_hash}"'})
    return artifact_response(request, backend.artifacts.get(analysis, key, spec.type), record.content_hash)


@router.get("/analyses/{aid}", response_model=AnalysisOut)
def get_analysis(aid: str, backend: BackendDep) -> AnalysisOut:
    analysis = _analysis(backend, aid)
    repo_key = (
        backend.metadata.projects.repository_by_id(analysis.repository_id).key
        if analysis.repository_id
        else None
    )
    counts: dict[int, Counter[str]] = {}
    head = head_snapshot_of(analysis)
    for run in backend.metadata.step_runs.list_for_analysis(aid):
        if run.snapshot_sha in (None, head) or run.stage == 1:
            counts.setdefault(run.stage, Counter())[run.status] += 1
    base = AnalysisSummaryOut.of(analysis, repo_key).model_dump()
    return AnalysisOut(
        **base,
        config_hash=analysis.config_hash,
        pipeline_version=analysis.pipeline_version,
        coverage=analysis.coverage,
        tool_versions=analysis.tool_versions,
        data_snapshots=analysis.data_snapshots,
        robustness=analysis.robustness,
        system_parts=[SystemPartOut(**p.__dict__) for p in analysis.system_parts]
        if analysis.system_parts
        else None,
        stages=[StageProgress(stage=s, counts=dict(c)) for s, c in sorted(counts.items())],
        views=list(backend.artifacts.keys(analysis, "view.*")) if analysis.status == "succeeded" else [],
    )


@router.get("/analyses/{aid}/events")
async def events(aid: str, request: Request, backend: BackendDep) -> EventSourceResponse:
    """SSE: replays the recorded step runs, then streams live progress until ``done``/``failed``."""
    analysis = _analysis(backend, aid)

    async def stream() -> AsyncIterator[dict[str, str]]:
        for run in backend.metadata.step_runs.list_for_analysis(aid):
            yield {
                "event": "step_finished",
                "data": json.dumps(
                    {
                        "step": run.step_id,
                        "stage": run.stage,
                        "module": run.module_id,
                        "status": run.status,
                        "snapshot": run.snapshot_sha,
                        "durationMs": run.duration_ms,
                    }
                ),
            }
        current = _analysis(backend, aid)
        if current.status in TERMINAL:
            yield {
                "event": "done" if current.status == "succeeded" else "failed",
                "data": json.dumps({"status": current.status}),
            }
            return
        loop = asyncio.get_running_loop()
        iterator = iter(backend.progress_feed.subscribe(aid, timeout_s=15.0))
        while not await request.is_disconnected():
            item = await loop.run_in_executor(None, next, iterator, None)
            if item is None:
                current = _analysis(backend, aid)
                if current.status in TERMINAL:
                    yield {
                        "event": "done" if current.status == "succeeded" else "failed",
                        "data": json.dumps({"status": current.status}),
                    }
                    return
                iterator = iter(backend.progress_feed.subscribe(aid, timeout_s=15.0))
                yield {"event": "ping", "data": "{}"}
                continue
            yield {
                "event": str(item.get("event", "message")),
                "data": json.dumps(item.get("data", item), default=str),
            }
            if item.get("event") in ("done", "failed"):
                return

    del analysis
    return EventSourceResponse(stream())


@router.get("/analyses/{aid}/overview", responses={200: {"model": OverviewView}})
def overview(aid: str, request: Request, backend: BackendDep) -> Response:
    return _view(request, backend, _ready(backend, aid), Key.VIEW_OVERVIEW)


@router.get("/analyses/{aid}/methodology", responses={200: {"model": MethodologyView}})
def methodology(aid: str, request: Request, backend: BackendDep) -> Response:
    return _view(request, backend, _ready(backend, aid), Key.VIEW_METHODOLOGY)


@router.get("/analyses/{aid}/views/{view_key:path}")
def view(aid: str, view_key: str, request: Request, backend: BackendDep) -> Response:
    if not view_key.startswith("view."):
        raise Problem(404, "Unknown view", "view keys start with 'view.'")
    return _view(request, backend, _ready(backend, aid), view_key)


@router.get("/analyses/{aid}/graph", responses={200: {"model": GraphView}})
def graph(
    aid: str,
    request: Request,
    backend: BackendDep,
    level: str = Query(default="module", pattern="^(subsystem|module|dir|file)$"),
    scope: str = "repo:",
) -> Response:
    return _view(request, backend, _ready(backend, aid), graph_view_key(level, scope))  # type: ignore[arg-type]


@router.get("/analyses/{aid}/dsm", responses={200: {"model": DsmView}})
def dsm(
    aid: str, request: Request, backend: BackendDep, level: str = Query(default="module", pattern="^module$")
) -> Response:
    return _view(request, backend, _ready(backend, aid), Key.VIEW_DSM_MODULE)


@router.get("/analyses/{aid}/treemap", responses={200: {"model": TreemapView}})
def treemap(aid: str, request: Request, backend: BackendDep) -> Response:
    return _view(request, backend, _ready(backend, aid), Key.VIEW_TREEMAP)


@router.get("/analyses/{aid}/artifacts/metrics.parquet")
def metrics_parquet(aid: str, backend: BackendDep) -> Response:
    data, record = backend.artifacts.raw(_ready(backend, aid), Key.EXPORT_METRICS_PARQUET)
    return Response(
        data,
        media_type=record.media_type,
        headers={"Content-Disposition": f'attachment; filename="metrics-{aid}.parquet"'},
    )


@router.get("/analyses/{aid}/findings", response_model=FindingPageOut)
def findings(
    aid: str,
    backend: BackendDep,
    dimension: str | None = None,
    severity: str | None = None,
    module: str | None = None,
    rule: str | None = None,
    q: str | None = None,
    verdict: str | None = None,
    candidate: bool | None = None,
    repo: str | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
) -> FindingPageOut:
    _ready(backend, aid)
    page = backend.metadata.findings.query(
        aid,
        FindingFilter(
            dimension=dimension,
            severity=severity,
            module=module,
            rule=rule,
            q=q,
            candidate=candidate,
            verdict=verdict,
            repo=repo,
        ),
        cursor,
        limit,
    )
    return FindingPageOut(
        items=[f for _r, f in page.items],
        ranks=[r for r, _f in page.items],
        next_cursor=page.next_cursor,
        total=page.total,
    )


@router.get("/analyses/{aid}/findings/{fingerprint}", response_model=FindingDetail)
def finding_detail(aid: str, fingerprint: str, backend: BackendDep) -> FindingDetail:
    analysis = _ready(backend, aid)
    found = backend.metadata.findings.get(aid, fingerprint)
    if found is None:
        raise Problem(404, "Not Found", f"finding {fingerprint}")
    rank, finding = found
    snippets = []
    for span in finding.all_spans[:20]:
        snippet = backend.metadata.snippets.find(aid, span.repo, span.path, span.start_line, span.end_line)
        if snippet is not None:
            snippets.append(
                SnippetView(
                    span=span,
                    language=snippet.language,
                    content=snippet.content,
                    highlight=(span.start_line, span.end_line),
                    first_line=snippet.start_line,
                )
            )
    rule = backend.rules.rules.get(finding.rule_id)
    previews = backend.artifacts.maybe(analysis, Key.JUDGE_PREVIEWS, LlmPreviewSet)
    preview = next((p for p in previews.previews if p.fingerprint == fingerprint), None) if previews else None
    return FindingDetail(
        finding=finding,
        rank=rank,
        snippets=tuple(snippets),
        rule=RuleSummary(
            id=rule.id,
            title=rule.title_template,
            dimension=str(rule.dimension),
            module=rule.module,
            literature=rule.literature,
            one_liner=rule.explain.one_liner,
        )
        if rule
        else None,
        explain=rule.explain.why_important if rule else None,
        preview=preview,
    )


@router.post(
    "/analyses/{aid}/findings/{fingerprint}/judgement",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_judgement(aid: str, fingerprint: str, backend: BackendDep) -> JobAccepted:
    return JobAccepted(job_id=backend.service.request_judgement(aid, fingerprint).id)


@router.get("/analyses/{aid}/measures", response_model=list[MeasureOut])
def measures(aid: str, backend: BackendDep) -> list[MeasureOut]:
    _ready(backend, aid)
    return [MeasureOut(rank=r, measure=m) for r, m in backend.metadata.measures.list_for_analysis(aid)]


@router.get("/analyses/{aid}/metrics/{metric_id}", response_model=MetricValuesOut)
def metric_values(
    aid: str, metric_id: str, backend: BackendDep, level: str | None = None, entity: str | None = None
) -> MetricValuesOut:
    analysis = _ready(backend, aid)
    rows: list[MetricRow] = []
    for key in backend.artifacts.keys(analysis, "metrics/*"):
        table = backend.artifacts.get(analysis, key, MetricTable)
        rows.extend(
            r
            for r in table.rows
            if r.metric_id == metric_id
            and (level is None or r.entity_id.startswith(f"{level}:"))
            and (entity is None or r.entity_id == entity)
        )
    return MetricValuesOut(
        metric_id=metric_id,
        definition=backend.rules.metrics.get(metric_id),
        rows=sorted(rows, key=lambda r: r.entity_id),
    )


@router.get("/analyses/{aid}/timeline", response_model=TimelineSeriesSet)
def timeline(aid: str, backend: BackendDep, metrics: str | None = None) -> TimelineSeriesSet:
    series = backend.artifacts.maybe(_ready(backend, aid), Key.TIMELINE_SERIES, TimelineSeriesSet)
    if series is None:
        raise Problem(
            404, "Timeline not available", "no timeline for this analysis (system analyses have none)"
        )
    if metrics:
        wanted = {m.strip() for m in metrics.split(",") if m.strip()}
        series = series.model_copy(
            update={"series": tuple(s for s in series.series if s.metric_id in wanted)}
        )
    return series


@router.get("/analyses/{aid}/entities/{entity_id:path}", response_model=EntityDetailOut)
def entity(aid: str, entity_id: str, backend: BackendDep) -> EntityDetailOut:
    analysis = _ready(backend, aid)
    graph_model = backend.artifacts.get(analysis, Key.MODEL_GRAPH, CodeGraph)
    found = graph_model.entity_index.get(entity_id)
    if found is None:
        raise Problem(404, "Not Found", f"entity {entity_id}")
    metrics: list[MetricRow] = []
    for key in backend.artifacts.keys(analysis, "metrics/*"):
        metrics.extend(
            r for r in backend.artifacts.get(analysis, key, MetricTable).rows if r.entity_id == entity_id
        )
    ranked = backend.artifacts.maybe(
        analysis, Key.FINDINGS_RANKED_INPUT, FindingList
    ) or backend.artifacts.maybe(analysis, Key.FINDINGS_ALL, FindingList)
    fps = [f.fingerprint for f in (ranked.findings if ranked else ()) if entity_id in f.entity_ids]
    neighbours = [
        NeighbourOut(edge=e, direction="out" if e.source == entity_id else "in")
        for e in graph_model.edges
        if (e.source == entity_id or e.target == entity_id) and e.kind.value != "contains"
    ][:200]
    cochange = backend.artifacts.maybe(analysis, Key.HISTORY_COCHANGE, CoChangeTable)
    partners = sorted(
        (
            (p.b if p.a == entity_id else p.a, p.coupling_min)
            for p in (cochange.pairs if cochange else ())
            if entity_id in (p.a, p.b)
        ),
        key=lambda x: -x[1],
    )[:20]
    return EntityDetailOut(
        entity=found,
        metrics=sorted(metrics, key=lambda r: r.metric_id),
        finding_fingerprints=fps,
        neighbours=neighbours,
        cochange_partners=partners,
        children=list(graph_model.children(entity_id))[:300],
    )


@router.get("/analyses/{aid}/search", response_model=SearchOut)
def search(
    aid: str,
    backend: BackendDep,
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=30, ge=1, le=100),
) -> SearchOut:
    analysis = _ready(backend, aid)
    needle = q.lower()
    hits: list[SearchHit] = []

    def score(text: str) -> float:
        lowered = text.lower()
        if lowered == needle:
            return 3.0
        if lowered.startswith(needle):
            return 2.0
        return 1.0 if needle in lowered else 0.0

    graph_model = backend.artifacts.maybe(analysis, Key.MODEL_GRAPH, CodeGraph)
    kinds = {
        "module": "module",
        "file": "file",
        "class": "symbol",
        "interface": "symbol",
        "function": "symbol",
        "method": "symbol",
        "endpoint": "endpoint",
    }
    for e in graph_model.entities if graph_model else ():
        kind = kinds.get(e.kind.value)
        if kind and (s := max(score(e.name), 0.9 * score(e.id))) > 0:
            hits.append(SearchHit(kind=kind, id=e.id, label=e.name, detail=e.id, score=s))  # type: ignore[arg-type]
    found = backend.artifacts.maybe(analysis, Key.FINDINGS_RANKED_INPUT, FindingList)
    for f in found.findings if found else ():
        if (s := max(score(f.title), score(f.rule_id))) > 0:
            hits.append(
                SearchHit(kind="finding", id=f.fingerprint, label=f.title, detail=f.rule_id, score=s + 0.5)
            )
    for m in backend.rules.metrics.values():
        if (s := max(score(m.name), score(m.id))) > 0:
            hits.append(SearchHit(kind="metric", id=m.id, label=m.name, detail=m.one_liner, score=s))
    hits.sort(key=lambda h: (-h.score, h.kind, h.label, h.id))
    return SearchOut(query=q, hits=hits[:limit])


def _validated_path(backend: Backend, analysis: AnalysisRecord, path: str) -> None:
    if (
        not path
        or path.startswith(("/", "\\"))
        or "\\" in path
        or any(p in ("", ".", "..") for p in path.split("/"))
    ):
        raise Problem(400, "Invalid path", "paths are repo-relative POSIX paths without '..'")
    inventory = backend.artifacts.maybe(analysis, Key.INVENTORY_FILES, FileInventory)
    if inventory is None or path not in inventory.by_path():
        raise Problem(404, "Not Found", "path is not part of the analysed snapshot")


def _mirror_show(
    backend: Backend, analysis: AnalysisRecord, repo: str, path: str
) -> tuple[bytes, str] | None:
    """Fallback via ``git show <sha>:<path>`` from the mirror, if the mirror still exists."""
    if analysis.kind == "system":
        part = next((p for p in analysis.system_parts or () if p.repository_key == repo), None)
        if part is None:
            return None
        record = backend.metadata.analyses.get(part.analysis_id)
        relative = path[len(repo) + 1 :] if path.startswith(repo + "/") else path
    else:
        record, relative = analysis, path
    if record.repository_id is None or record.commit_sha is None:
        return None
    mirror = backend.mirrors.path_for(
        backend.mirror_source(backend.metadata.projects.repository_by_id(record.repository_id))
    )
    if not (mirror / "HEAD").exists():
        return None
    data = backend.git(mirror).show(record.commit_sha, relative)
    return (data, record.commit_sha) if data is not None else None


@router.get("/analyses/{aid}/snippet", response_model=SnippetOut)
def snippet(
    aid: str, backend: BackendDep, path: str, start: int = Query(ge=1), end: int = Query(ge=1), repo: str = ""
) -> SnippetOut:
    analysis = _ready(backend, aid)
    if end < start or end - start + 1 > MAX_SNIPPET_LINES:
        raise Problem(400, "Invalid range", f"at most {MAX_SNIPPET_LINES} lines, end >= start")
    _validated_path(backend, analysis, path)
    stored = backend.metadata.snippets.find(aid, repo, path, start, end)
    if stored is not None:
        offset = start - stored.start_line
        lines = stored.content.split("\n")[offset : offset + (end - start + 1)]
        return SnippetOut(
            repo=repo,
            path=path,
            start_line=start,
            end_line=end,
            commit_sha=stored.commit_sha,
            language=stored.language,
            content="\n".join(lines),
            source="snippets",
        )
    shown = _mirror_show(backend, analysis, repo, path)
    if shown is None:
        raise Problem(404, "Snippet not available", "not stored and the mirror is gone")
    data, sha = shown
    lines = data.decode("utf-8", errors="replace").split("\n")[start - 1 : end]
    return SnippetOut(
        repo=repo,
        path=path,
        start_line=start,
        end_line=start + len(lines) - 1 if lines else start,
        commit_sha=sha,
        language=None,
        content="\n".join(lines),
        source="mirror",
    )


@router.get("/analyses/{aid}/file", response_model=FileOut)
def file(aid: str, backend: BackendDep, path: str, repo: str = "") -> FileOut:
    analysis = _ready(backend, aid)
    _validated_path(backend, analysis, path)
    shown = _mirror_show(backend, analysis, repo, path)
    if shown is None:
        raise Problem(404, "File not available", "the mirror is gone")
    data, sha = shown
    if len(data) > MAX_FILE_BYTES:
        raise Problem(413, "File too large", f"at most {MAX_FILE_BYTES} bytes")
    inventory = backend.artifacts.maybe(analysis, Key.INVENTORY_FILES, FileInventory)
    language = inventory.by_path()[path].language if inventory else None
    return FileOut(
        repo=repo,
        path=path,
        commit_sha=sha,
        language=language,
        content=data.decode("utf-8", errors="replace"),
        size_bytes=len(data),
    )


@router.post(
    "/analyses/{aid}/robustness-check", response_model=JobAccepted, status_code=status.HTTP_202_ACCEPTED
)
def robustness_check(aid: str, backend: BackendDep) -> JobAccepted:
    return JobAccepted(job_id=backend.service.request_robustness_check(aid).id)
