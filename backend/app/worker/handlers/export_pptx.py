"""Worker handler ``export_pptx`` – owned by EX-01.

Loads the view models the deck needs besides the report (``DeckContext``) from the analysis' artefacts and
delegates to the backbone export flow with a renderer bound to that context. Missing artefacts are simply
absent (the deck shows "not available"), they never fail the export."""

from app.contracts.artifacts import Key
from app.domain.models.analysis import SurvivalCurves
from app.domain.models.comparison import Comparison
from app.domain.models.findings import FindingList, SnippetSet
from app.domain.models.timeline import TimelineSeriesSet
from app.domain.models.views import (
    ArchitectureInsightsView,
    HotspotsView,
    MethodologyView,
    OverviewView,
    SecurityView,
    TimelineView,
)
from app.ports.metadata import AnalysisRecord, JobRecord, NotFound
from app.renderers.pptx import DeckContext, PptxRenderer
from app.worker.context import HandlerEnv, HandlerResult
from app.worker.handlers.exporting import run_export


def load_context(job: JobRecord, env: HandlerEnv) -> DeckContext:
    backend = env.backend
    meta = backend.metadata
    artifacts = backend.artifacts
    if job.payload.get("analysis_id"):
        analysis = meta.analyses.get(str(job.payload["analysis_id"]))
        findings = artifacts.maybe(analysis, Key.FINDINGS_ALL, FindingList)
        snippets = artifacts.maybe(analysis, Key.FINDINGS_SNIPPETS, SnippetSet)
        return DeckContext(
            findings=findings.findings if findings is not None else (),
            snippets=snippets.snippets if snippets is not None else (),
            overview=artifacts.maybe(analysis, Key.VIEW_OVERVIEW, OverviewView),
            hotspots=artifacts.maybe(analysis, Key.VIEW_HOTSPOTS, HotspotsView),
            timeline=artifacts.maybe(analysis, Key.VIEW_TIMELINE, TimelineView),
            series=artifacts.maybe(analysis, Key.TIMELINE_SERIES, TimelineSeriesSet),
            security=artifacts.maybe(analysis, Key.VIEW_SECURITY, SecurityView),
            methodology=artifacts.maybe(analysis, Key.VIEW_METHODOLOGY, MethodologyView),
            architecture=artifacts.maybe(analysis, Key.VIEW_ARCHITECTURE_INSIGHTS, ArchitectureInsightsView),
        )
    record = meta.comparisons.get(str(job.payload["comparison_id"]))
    if record.data is None:
        return DeckContext()
    comparison = Comparison.model_validate(record.data)
    head: AnalysisRecord | None
    try:
        head = meta.analyses.get(comparison.head.analysis_id)
    except NotFound:
        head = None
    if head is None:
        return DeckContext()
    return DeckContext(
        survival=artifacts.maybe(head, Key.EVOLUTION_SURVIVAL, SurvivalCurves),
        methodology=artifacts.maybe(head, Key.VIEW_METHODOLOGY, MethodologyView),
    )


def handle(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    return run_export(job, env, (PptxRenderer(load_context(job, env)),))
