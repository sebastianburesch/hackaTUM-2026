"""Jobs, exports, admin and service endpoints (Abschnitt 16.1)."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, status
from fastapi.responses import Response

from app.api.deps import BackendDep
from app.api.dto import (
    CompareExportIn,
    ExportIn,
    ExportOut,
    HealthOut,
    JobOut,
    LlmUsageOut,
    VersionOut,
)
from app.api.problems import Problem
from app.domain.models.common import PRODUCT_NAME
from app.ports.tools import ToolName

router = APIRouter()
public = APIRouter(tags=["service"])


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
    "/analyses/{aid}/compare/exports",
    response_model=ExportOut,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["exports"],
)
def export_comparison(aid: str, body: CompareExportIn, backend: BackendDep) -> ExportOut:
    """Export of the comparison of two snapshots of the analysis (PowerPoint or report)."""
    backend.compare.compare(backend.metadata.analyses.get(aid), body.base, body.head)  # validates both SHAs
    return ExportOut.of(
        backend.service.request_export(body.type, analysis_id=aid, base_sha=body.base, head_sha=body.head)
    )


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
