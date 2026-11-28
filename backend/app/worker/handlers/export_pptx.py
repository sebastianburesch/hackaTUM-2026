"""Worker handler ``export_pptx`` – owned by EX-01.

Loads the view models the deck needs besides the report (``DeckContext``) from the analysis' artefacts and
delegates to the backbone export flow with a renderer bound to that context. Missing artefacts are simply
absent (the deck shows "not available"), they never fail the export."""

from app.contracts.artifacts import Key
from app.domain.models.analysis import SurvivalCurves
from app.domain.models.findings import FindingList, SnippetSet
from app.domain.models.views import ActionsView, HotspotsView, OverviewView, SecurityView
from app.ports.metadata import JobRecord
from app.renderers.pptx import DeckContext, PptxRenderer
from app.worker.context import HandlerEnv, HandlerResult
from app.worker.handlers.exporting import run_export


def load_context(job: JobRecord, env: HandlerEnv) -> DeckContext:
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


def handle(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    return run_export(job, env, (PptxRenderer(load_context(job, env)),))
