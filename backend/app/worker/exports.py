"""Export job handlers (EX-01…EX-03): load the ``Report`` – or compute the ``Comparison`` of two snapshots – plus the
view models a renderer needs besides it, render with theme and images, store the file in the CAS. Renderers never
touch the database; missing artefacts are simply absent (the output shows "not available"), they never fail the
export. A missing PDF runtime (WeasyPrint/Pango outside the worker image) fails the export permanently with code
``unavailable`` instead of retrying."""

import json
from pathlib import Path
from typing import Any

import structlog

from app.contracts.artifacts import Key
from app.contracts.plugins import RenderAssets, Renderer
from app.domain.models.analysis import SurvivalCurves
from app.domain.models.comparison import Comparison
from app.domain.models.findings import FindingList, RankedFingerprints, SnippetSet
from app.domain.models.report import Report
from app.domain.models.views import ActionsView, HotspotsView, OverviewView, RuleSummary, SecurityView
from app.domain.models.visual import ImageSet
from app.ports.metadata import JobRecord
from app.renderers.pptx import DeckContext, PptxRenderer
from app.renderers.report import (
    HtmlReportRenderer,
    MarkdownReportRenderer,
    PdfReportRenderer,
    RendererUnavailable,
    ReportContext,
)
from app.renderers.sarif import SarifContext, SarifRenderer
from app.worker.context import HandlerEnv, HandlerResult, PermanentJobError

_REPO = Path(__file__).resolve().parents[3]
TOKEN_FILES = (
    _REPO / "packages" / "design-tokens" / "tokens.json",  # local checkout
    Path("/app/design-tokens/tokens.json"),  # container image (COPY in backend/Dockerfile)
)

log = structlog.get_logger("export")


def theme_from_tokens(tokens: dict[str, Any]) -> dict[str, object]:
    """Same mapping as ``packages/design-tokens/build.mjs`` writes to ``dist/pptx-theme.json``: light colours as
    opaque ``#RRGGBB``, the UI font and the text sizes in px."""
    light: dict[str, str] = tokens["color"]["light"]
    return {
        "colors": {k: v[:7].upper() for k, v in sorted(light.items())},
        "fonts": {"sans": "Inter", "mono": "Consolas"},
        "sizes": {k: float(str(t["size"]).removesuffix("rem")) * 16 for k, t in tokens["font"]["text"].items()},
    }


def load_theme() -> dict[str, object]:
    """The design tokens of the UI for the exports. Without them every export falls back to unstyled defaults,
    so a missing token file is an error in the logs (the export still renders)."""
    for path in TOKEN_FILES:
        if path.exists():
            return theme_from_tokens(json.loads(path.read_text(encoding="utf-8")))
    log.error("design_tokens_missing", searched=[str(p) for p in TOKEN_FILES])
    return {}


def comparison_of(job: JobRecord, env: HandlerEnv) -> Comparison:
    """The comparison of the two snapshots named in the export job (computed, never stored)."""
    analysis = env.backend.metadata.analyses.get(str(job.payload["analysis_id"]))
    try:
        return env.backend.compare.compare(
            analysis, str(job.payload["base_sha"]), str(job.payload["head_sha"])
        )
    except ValueError as exc:
        raise PermanentJobError(str(exc), "invalid_comparison") from exc


def run_export(job: JobRecord, env: HandlerEnv, renderers: tuple[Renderer, ...]) -> HandlerResult:
    backend = env.backend
    meta = backend.metadata
    export_id = str(job.payload["export_id"])
    export_type = str(job.payload["type"])
    renderer = next((r for r in renderers if r.type == export_type), None)
    if renderer is None:
        meta.exports.set_result(export_id, "failed", None)
        raise PermanentJobError(f"no renderer for {export_type!r} yet", "not_implemented")
    meta.exports.set_result(export_id, "running", None)
    images: dict[str, bytes] = {}
    model: Report | Comparison
    analysis = meta.analyses.get(str(job.payload["analysis_id"]))
    if job.payload.get("base_sha") and job.payload.get("head_sha"):
        model = comparison_of(job, env)
    else:
        model = backend.artifacts.get(analysis, Key.REPORT, Report)
        image_set = backend.artifacts.maybe(analysis, Key.VIEW_IMAGES, ImageSet)
        if image_set is not None:
            for image in image_set.images:
                images[image.id] = backend.artifacts.raw(analysis, image.artifact_key)[0]
    workspace = backend.workspace(job.id, None)
    try:
        assets = RenderAssets(theme=load_theme(), images=images)
        result = renderer.render(model, assets, workspace.out)
        blob = backend.store.put(result.path.read_bytes(), result.media_type)
    finally:
        workspace.cleanup()
    meta.exports.set_result(export_id, "succeeded", blob.path)
    return HandlerResult("succeeded", {"export_id": export_id, "content_hash": blob.content_hash})


# --- EX-01 pptx ---


def _deck_context(job: JobRecord, env: HandlerEnv) -> DeckContext:
    backend = env.backend
    meta = backend.metadata
    artifacts = backend.artifacts
    analysis = meta.analyses.get(str(job.payload["analysis_id"]))
    if job.payload.get("base_sha") and job.payload.get("head_sha"):
        # comparison deck: the survival curves of the analysis feed the AI-era slide
        return DeckContext(survival=artifacts.maybe(analysis, Key.EVOLUTION_SURVIVAL, SurvivalCurves))
    findings = artifacts.maybe(analysis, Key.FINDINGS_ALL, FindingList)
    snippets = artifacts.maybe(analysis, Key.FINDINGS_SNIPPETS, SnippetSet)
    return DeckContext(
        findings=findings.findings if findings is not None else (),
        snippets=snippets.snippets if snippets is not None else (),
        overview=artifacts.maybe(analysis, Key.VIEW_OVERVIEW, OverviewView),
        hotspots=artifacts.maybe(analysis, Key.VIEW_HOTSPOTS, HotspotsView),
        security=artifacts.maybe(analysis, Key.VIEW_SECURITY, SecurityView),
        actions=artifacts.maybe(analysis, Key.VIEW_ACTIONS, ActionsView),
    )


def handle_pptx(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    return run_export(job, env, (PptxRenderer(_deck_context(job, env)),))


# --- EX-03 report (HTML/PDF/Markdown) ---


def _report_context(job: JobRecord, env: HandlerEnv) -> ReportContext:
    if job.payload.get("base_sha") and job.payload.get("head_sha"):
        return ReportContext()  # comparisons: everything is in the Comparison model
    artifacts = env.backend.artifacts
    analysis = env.backend.metadata.analyses.get(str(job.payload["analysis_id"]))
    findings = artifacts.maybe(analysis, Key.FINDINGS_ALL, FindingList)
    return ReportContext(
        findings=findings.findings if findings is not None else (),
        ranked=artifacts.maybe(analysis, Key.REPORT_TOP_FINDINGS, RankedFingerprints),
        overview=artifacts.maybe(analysis, Key.VIEW_OVERVIEW, OverviewView),
        security=artifacts.maybe(analysis, Key.VIEW_SECURITY, SecurityView),
        actions=artifacts.maybe(analysis, Key.VIEW_ACTIONS, ActionsView),
    )


def handle_report(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    context = _report_context(job, env)
    renderers = (HtmlReportRenderer(context), PdfReportRenderer(context), MarkdownReportRenderer(context))
    try:
        return run_export(job, env, renderers)
    except RendererUnavailable as exc:
        env.backend.metadata.exports.set_result(str(job.payload["export_id"]), "failed", None)
        raise PermanentJobError(str(exc), "unavailable") from exc


# --- EX-02 SARIF ---


def _sarif_context(job: JobRecord, env: HandlerEnv) -> SarifContext:
    # ``public_base_url`` (CCR-0131) becomes the tool's informationUri when it is configured.
    base_url = getattr(env.backend.settings, "public_base_url", None)
    base = base_url if isinstance(base_url, str) and base_url else None
    if not job.payload.get("analysis_id"):
        return SarifContext(help_base_url=base)  # comparisons are rejected by the export service
    backend = env.backend
    analysis = backend.metadata.analyses.get(str(job.payload["analysis_id"]))
    findings = backend.artifacts.maybe(analysis, Key.FINDINGS_ALL, FindingList)
    rules = tuple(
        RuleSummary(
            id=r.id,
            title=r.title_template,
            dimension=str(r.dimension),
            module=r.module,
            literature=r.literature,
            one_liner=r.explain.one_liner,
        )
        for r in (backend.rules.rules[k] for k in sorted(backend.rules.rules))
    )
    return SarifContext(
        findings=findings.findings if findings is not None else (),
        rules=rules,
        help_base_url=base,
    )


def handle_sarif(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    return run_export(job, env, (SarifRenderer(_sarif_context(job, env)),))
