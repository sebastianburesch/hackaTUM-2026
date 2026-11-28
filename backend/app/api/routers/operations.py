"""Comparisons, jobs, exports, admin and service endpoints (Abschnitt 16.1)."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, status
from fastapi.responses import Response

from app.api.deps import BackendDep
from app.api.dto import (
    CompareSide,
    ComparisonAccepted,
    ComparisonIn,
    ComparisonOut,
    ExportIn,
    ExportOut,
    HealthOut,
    JobOut,
    LlmUsageOut,
    VersionOut,
)
from app.api.problems import Problem
from app.bootstrap import Backend
from app.comparison import presets
from app.domain.models.common import PRODUCT_NAME
from app.ports.metadata import AnalysisRecord, ComparisonRecord
from app.ports.tools import ToolName

router = APIRouter()
public = APIRouter(tags=["service"])


def _comparison_out(c: ComparisonRecord) -> ComparisonOut:
    return ComparisonOut(
        id=c.id,
        project_id=c.project_id,
        base_analysis_id=c.base_analysis_id,
        head_analysis_id=c.head_analysis_id,
        status=c.status,
        verdict=c.verdict,
        preset=c.preset,
        data=c.data,
        created_at=c.created_at,
        finished_at=c.finished_at,
    )


def _resolve_side(
    backend: Backend, pid: str, repo_key: str | None, side: CompareSide, which: str, head_sha: str | None
) -> tuple[AnalysisRecord, list[str]]:
    """Find or enqueue the analysis for one side (SHA, ref or preset)."""
    sha, ref = side.sha, side.ref
    if side.preset:
        # same git resolution as GET /compare-presets, otherwise every preset is "unavailable" (CCR-0126)
        repo = backend.metadata.projects.repository(pid, repo_key) if repo_key else None
        mirror = backend.mirrors.path_for(backend.mirror_source(repo)) if repo is not None else None
        git = backend.git(mirror) if mirror is not None and (mirror / "HEAD").exists() else None
        resolved = next((p for p in presets(git, head_sha) if p.id == side.preset), None)
        if resolved is None or not resolved.available:
            raise Problem(422, "Unknown preset", f"preset {side.preset!r} is not available (BE-26)")
        sha = resolved.base_sha if which == "base" else resolved.head_sha
    if not (sha or ref):
        raise Problem(422, "Validation failed", f"{which} needs sha, ref or preset")
    result = backend.service.request_analyses(pid, repo_key=repo_key, sha=sha, ref=None if sha else ref)
    if not result.analysis_ids:
        raise Problem(409, "Analysis could not be requested")
    return backend.metadata.analyses.get(result.analysis_ids[0]), list(result.job_ids)


@router.post(
    "/projects/{pid}/comparisons",
    response_model=ComparisonAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["comparisons"],
)
def create_comparison(pid: str, body: ComparisonIn, backend: BackendDep) -> ComparisonAccepted:
    if body.system:
        raise Problem(501, "Not implemented", "system comparisons are provided by BE-26")
    repos = list(backend.metadata.projects.repositories(pid))
    repo_key = body.repo_key or (repos[0].key if len(repos) == 1 else None)
    if repo_key is None:
        raise Problem(422, "Validation failed", "repoKey is required for projects with several repositories")
    latest = backend.metadata.analyses.latest_succeeded(
        pid, backend.metadata.projects.repository(pid, repo_key).id
    )
    base, base_jobs = _resolve_side(
        backend, pid, repo_key, body.base, "base", latest.commit_sha if latest else None
    )
    head, head_jobs = _resolve_side(
        backend, pid, repo_key, body.head, "head", latest.commit_sha if latest else None
    )
    comparison_id, job_id = backend.service.request_comparison(
        pid, base, head, preset=body.base.preset or body.head.preset, depends_on=base_jobs + head_jobs
    )
    return ComparisonAccepted(
        comparison_id=comparison_id, job_ids=[j for j in (*base_jobs, *head_jobs, job_id) if j]
    )


@router.get("/comparisons/{cid}", response_model=ComparisonOut, tags=["comparisons"])
def get_comparison(cid: str, backend: BackendDep) -> ComparisonOut:
    return _comparison_out(backend.metadata.comparisons.get(cid))


@router.get("/jobs/{jid}", response_model=JobOut, tags=["jobs"])
def get_job(jid: str, backend: BackendDep) -> JobOut:
    return JobOut.of(backend.metadata.jobs.get(jid))


@router.post("/jobs/{jid}/cancel", response_model=JobOut, tags=["jobs"])
def cancel_job(jid: str, backend: BackendDep) -> JobOut:
    return JobOut.of(backend.metadata.jobs.request_cancel(jid))


@router.post(
    "/analyses/{aid}/exports",
    response_model=ExportOut,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["exports"],
)
def export_analysis(aid: str, body: ExportIn, backend: BackendDep) -> ExportOut:
    return ExportOut.of(backend.service.request_export(body.type, analysis_id=aid))


@router.post(
    "/comparisons/{cid}/exports",
    response_model=ExportOut,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["exports"],
)
def export_comparison(cid: str, body: ExportIn, backend: BackendDep) -> ExportOut:
    backend.metadata.comparisons.get(cid)
    return ExportOut.of(backend.service.request_export(body.type, comparison_id=cid))


@router.get("/exports/{eid}", response_model=ExportOut, tags=["exports"])
def get_export(eid: str, backend: BackendDep) -> ExportOut:
    return ExportOut.of(backend.metadata.exports.get(eid))


MEDIA = {
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", "pptx"),
    "sarif": ("application/sarif+json", "sarif"),
    "report_html": ("text/html", "html"),
    "report_pdf": ("application/pdf", "pdf"),
    "report_md": ("text/markdown", "md"),
}


@router.get("/exports/{eid}/download", tags=["exports"])
def download_export(eid: str, backend: BackendDep) -> Response:
    export = backend.metadata.exports.get(eid)
    if export.status != "succeeded" or export.path is None:
        raise Problem(409, "Export not ready", f"export is {export.status}")
    media, ext = MEDIA[export.type]
    data = backend.store.absolute(export.path).read_bytes()
    return Response(
        data,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="reposcope-{eid}.{ext}"'},
    )


@router.get("/admin/llm-usage", response_model=LlmUsageOut, tags=["admin"])
def llm_usage(backend: BackendDep) -> LlmUsageOut:
    calls = backend.metadata.llm_calls.recent(limit=500)
    today = datetime.now(UTC) - timedelta(days=1)
    return LlmUsageOut(
        calls=len(calls),
        cached_calls=sum(1 for c in calls if c.cached),
        input_tokens=sum(c.input_tokens for c in calls),
        output_tokens=sum(c.output_tokens for c in calls),
        cost_eur=round(sum(c.cost_eur for c in calls), 4),
        cost_today_eur=round(backend.metadata.llm_calls.cost_since(today), 4),
        daily_budget_eur=backend.settings.llm_daily_budget_eur,
        recent=[
            {
                "id": c.id,
                "purpose": c.purpose,
                "model": c.model,
                "inputTokens": c.input_tokens,
                "outputTokens": c.output_tokens,
                "costEur": c.cost_eur,
                "cached": c.cached,
                "valid": c.valid,
                "createdAt": c.created_at.isoformat(),
            }
            for c in calls[:50]
        ],
    )


@public.get("/health", response_model=HealthOut)
def health(backend: BackendDep) -> HealthOut:
    return HealthOut(status="ok", metadata="postgres" if backend.settings.database_url else "memory")


@public.get("/version", response_model=VersionOut)
def version(backend: BackendDep) -> VersionOut:
    return VersionOut(
        product_name=PRODUCT_NAME,
        pipeline_version=backend.config.pipeline_version,
        config_hash=backend.config_hash,
        rules_version=backend.rules.version,
        real_steps=list(backend.registry.real_step_ids),
        stub_fixture=backend.config.stub_fixture,
        tool_versions={t.value: v for t in ToolName if (v := backend.tools.version(t)) is not None},
    )
