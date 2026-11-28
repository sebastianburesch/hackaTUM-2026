"""Worker handler ``export_report`` – owned by EX-03.

Loads the view models the report needs besides the ``Report`` (``ReportContext``) and delegates to the backbone
export flow with the HTML/PDF/Markdown renderers bound to them. A missing PDF runtime (WeasyPrint/Pango outside
the worker image) fails the export permanently with code ``unavailable`` instead of retrying."""

from app.contracts.artifacts import Key
from app.domain.models.findings import FindingList, RankedFingerprints
from app.domain.models.views import MethodologyView, OverviewView, SecurityView, TimelineView
from app.ports.metadata import JobRecord
from app.renderers.report import (
    HtmlReportRenderer,
    MarkdownReportRenderer,
    PdfReportRenderer,
    RendererUnavailable,
    ReportContext,
)
from app.worker.context import HandlerEnv, HandlerResult, PermanentJobError
from app.worker.handlers.exporting import run_export


def load_context(job: JobRecord, env: HandlerEnv) -> ReportContext:
    if not job.payload.get("analysis_id"):
        return ReportContext()  # comparisons: everything is in the Comparison model
    artifacts = env.backend.artifacts
    analysis = env.backend.metadata.analyses.get(str(job.payload["analysis_id"]))
    findings = artifacts.maybe(analysis, Key.FINDINGS_ALL, FindingList)
    return ReportContext(
        findings=findings.findings if findings is not None else (),
        ranked=artifacts.maybe(analysis, Key.REPORT_TOP_FINDINGS, RankedFingerprints),
        overview=artifacts.maybe(analysis, Key.VIEW_OVERVIEW, OverviewView),
        timeline=artifacts.maybe(analysis, Key.VIEW_TIMELINE, TimelineView),
        security=artifacts.maybe(analysis, Key.VIEW_SECURITY, SecurityView),
        methodology=artifacts.maybe(analysis, Key.VIEW_METHODOLOGY, MethodologyView),
    )


def handle(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    context = load_context(job, env)
    renderers = (HtmlReportRenderer(context), PdfReportRenderer(context), MarkdownReportRenderer(context))
    try:
        return run_export(job, env, renderers)
    except RendererUnavailable as exc:
        env.backend.metadata.exports.set_result(str(job.payload["export_id"]), "failed", None)
        raise PermanentJobError(str(exc), "unavailable") from exc
