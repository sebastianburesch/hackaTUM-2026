"""Analysis read endpoints (Abschnitt 16.1). Thin wrappers over artifacts: filtering, pagination and search over
existing data only – the API computes nothing that is not an artifact (Abschnitt 16.2)."""

import asyncio
import json
from collections import Counter
from collections.abc import AsyncIterator

from fastapi import APIRouter, Query, Request, Response
from sse_starlette.sse import EventSourceResponse

from app.api.deps import BackendDep, artifact_response, require_succeeded
from app.api.dto import (
    ActionsIn,
    AnalysisOut,
    AnalysisSummaryOut,
    EntityDetailOut,
    FileOut,
    FindingPageOut,
    MetricValuesOut,
    NeighbourOut,
    SnippetOut,
    StageProgress,
    SystemPartOut,
)
from app.api.problems import Problem
from app.bootstrap import Backend
from app.contracts.artifacts import Key, spec_for
from app.contracts.steps import STEP_SPECS
from app.domain.models.common import BinaryArtifact
from app.domain.models.comparison import CompareOptions, Comparison
from app.domain.models.findings import Finding, FindingList
from app.domain.models.forensics import ErosionObject, ErosionReport
from app.domain.models.graph import CodeGraph
from app.domain.models.history import CoChangeTable
from app.domain.models.inventory import FileInventory
from app.domain.models.llm import LlmPreviewSet
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.origins import FindingOrigin
from app.domain.models.views import (
    ActionsView,
    FindingAction,
    FindingDetail,
    OverviewView,
    RuleSummary,
    SnippetView,
)
from app.domain.models.visual import GraphView, TreemapView, graph_view_key
from app.ports.metadata import AnalysisRecord, FindingFilter
from app.services.reads import head_snapshot_of
from app.steps.judge.actions import DEFAULT_LIMIT, finding_action, suggest_actions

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


_PLANNED: dict[tuple[str, str], dict[int, int]] = {}


def planned_steps(backend: Backend, kind: str) -> dict[int, int]:
    """Steps per stage of the execution plan for this analysis kind (cached per configuration)."""
    key = (kind, backend.config_hash)
    if key not in _PLANNED:
        enabled = {s.id: backend.config.step_enabled(s.id, s.enabled_by_default) for s in STEP_SPECS}
        plan = backend.registry.plan("system" if kind == "system" else "repo", enabled)
        _PLANNED[key] = dict(Counter(int(p.spec.stage) for p in plan.steps))
    return _PLANNED[key]


def _ranked_findings(backend: Backend, aid: str) -> list[Finding]:
    """All findings of the analysis in rank order (as persisted after the run)."""
    result: list[Finding] = []
    cursor: str | None = None
    while True:
        page = backend.metadata.findings.query(aid, FindingFilter(), cursor, 500)
        result.extend(f for _rank, f in page.items)
        cursor = page.next_cursor
        if cursor is None:
            return result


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
    planned = planned_steps(backend, analysis.kind)
    for stage in planned:
        counts.setdefault(stage, Counter())
    base = AnalysisSummaryOut.of(analysis, repo_key).model_dump()
    return AnalysisOut(
        **base,
        config_hash=analysis.config_hash,
        pipeline_version=analysis.pipeline_version,
        coverage=analysis.coverage,
        tool_versions=analysis.tool_versions,
        data_snapshots=analysis.data_snapshots,
        system_parts=[SystemPartOut(**p.__dict__) for p in analysis.system_parts]
        if analysis.system_parts
        else None,
        stages=[
            StageProgress(stage=s, counts=dict(c), planned=planned.get(s, 0))
            for s, c in sorted(counts.items())
        ],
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


@router.get("/analyses/{aid}/treemap", responses={200: {"model": TreemapView}})
def treemap(aid: str, request: Request, backend: BackendDep) -> Response:
    return _view(request, backend, _ready(backend, aid), Key.VIEW_TREEMAP)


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


@router.get("/analyses/{aid}/findings/{fingerprint}/origin", response_model=FindingOrigin)
def finding_origin(aid: str, fingerprint: str, backend: BackendDep) -> FindingOrigin:
    """When, in which commit and through which PR the finding appeared (computed on request, cached)."""
    return backend.origins.origin(_ready(backend, aid), fingerprint)


@router.get("/analyses/{aid}/erosion", response_model=ErosionReport)
def erosion_report(aid: str, backend: BackendDep) -> ErosionReport:
    """Erosion forensics: origin, growth and follow-up bug fixes of the erosion findings (on request, cached)."""
    return backend.forensics.report(_ready(backend, aid))


@router.get("/analyses/{aid}/erosion/{fingerprint}", response_model=ErosionObject)
def erosion_object(aid: str, fingerprint: str, backend: BackendDep) -> ErosionObject:
    """One erosion object, also outside the top of the report; 422 if the finding is not an erosion rule."""
    return backend.forensics.object(_ready(backend, aid), fingerprint)


@router.get("/analyses/{aid}/compare/options", response_model=CompareOptions, tags=["comparisons"])
def compare_options(aid: str, backend: BackendDep) -> CompareOptions:
    """The commits of this analysis that can be compared (timeline snapshots and HEAD) and the presets."""
    return backend.compare.options(_ready(backend, aid))


@router.get("/analyses/{aid}/compare", response_model=Comparison, tags=["comparisons"])
def compare_snapshots(aid: str, backend: BackendDep, base: str, head: str) -> Comparison:
    """Side-by-side comparison of two analysed commits of this analysis (computed on request, cached)."""
    return backend.compare.compare(_ready(backend, aid), base, head)


@router.post("/analyses/{aid}/actions", response_model=ActionsView)
def actions(aid: str, body: ActionsIn, backend: BackendDep) -> ActionsView:
    """The top actions for the ``limit`` most relevant findings (``null`` = all). The default limit is precomputed
    by the pipeline (``view.actions``); other limits ask the LLM now (answers are cached by prompt hash)."""
    analysis = _ready(backend, aid)
    if body.limit == DEFAULT_LIMIT:
        stored = backend.artifacts.maybe(analysis, Key.VIEW_ACTIONS, ActionsView)
        if stored is not None:
            return stored
    return suggest_actions(backend.llm, _ranked_findings(backend, aid), backend.rules, body.limit)


@router.post("/analyses/{aid}/findings/{fingerprint}/action", response_model=FindingAction)
def finding_action_endpoint(aid: str, fingerprint: str, backend: BackendDep) -> FindingAction:
    """A concrete action for one finding (LLM; without an LLM the rule's fix suggestion)."""
    _ready(backend, aid)
    found = backend.metadata.findings.get(aid, fingerprint)
    if found is None:
        raise Problem(404, "Not Found", f"finding {fingerprint}")
    return finding_action(backend.llm, found[1], backend.rules)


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
