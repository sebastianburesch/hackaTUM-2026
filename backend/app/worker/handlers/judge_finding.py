"""Worker handler ``judge_finding`` – owned by BE-23 (Steckbrief Einsatzstelle 5): LLM judgement on demand for a
finding outside the top-K. The UI shows the text block immediately and refreshes once the job is done.

Same packet, request, correction attempt and validation as the pipeline (``app.steps.judge``). A valid judgement
is attached to the stored finding (its rank is untouched – the LLM never reorders, Abschnitt 2.4). Without an LLM
the job succeeds with the text block and the preview of the request that would be sent.
"""

from app.contracts.artifacts import Key
from app.domain.models.analysis import ClassDesignTable
from app.domain.models.common import Provenance
from app.domain.models.findings import Finding, Judgement, SnippetSet
from app.domain.models.graph import CodeGraph
from app.ports.metadata import FindingFilter, JobRecord, Metadata
from app.steps.judge.llm import JudgeLlmParams, judge_packet
from app.steps.judge.packets import build_packet, snippet_source
from app.steps.judge.validate import decide
from app.worker.context import HandlerEnv, HandlerResult, PermanentJobError

PAGE = 500


def _attach(meta: Metadata, analysis_id: str, fingerprint: str, judgement: Judgement) -> None:
    ranked: list[tuple[int, Finding]] = []
    cursor: str | None = None
    while True:
        page = meta.findings.query(analysis_id, FindingFilter(), cursor, PAGE)
        ranked.extend(page.items)
        cursor = page.next_cursor
        if cursor is None:
            break
    updated = [
        (rank, f.model_copy(update={"judgement": judgement}) if f.fingerprint == fingerprint else f)
        for rank, f in ranked
    ]
    meta.findings.replace(analysis_id, updated)


def handle(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    backend = env.backend
    meta = backend.metadata
    analysis_id = str(job.payload.get("analysis_id") or "")
    fingerprint = str(job.payload.get("fingerprint") or "")
    analysis = meta.analyses.get(analysis_id)
    found = meta.findings.get(analysis_id, fingerprint)
    if found is None:
        raise PermanentJobError(f"finding {fingerprint} not found", "not_found")
    _, finding = found
    packet = build_packet(
        finding,
        source=snippet_source(backend.artifacts.maybe(analysis, Key.FINDINGS_SNIPPETS, SnippetSet)),
        classes=backend.artifacts.maybe(analysis, Key.DESIGN_CLASSES, ClassDesignTable),
        graph=backend.artifacts.maybe(analysis, Key.MODEL_GRAPH, CodeGraph),
    )
    params = JudgeLlmParams()
    outcome = judge_packet(
        backend.llm, packet, backend.settings.report_locale, params, params.analysis_token_budget
    )
    judgement, rejected = decide(outcome.raw, packet, finding.summary or finding.title)
    if judgement.provenance == Provenance.LLM:
        _attach(meta, analysis_id, fingerprint, judgement)
    env.log.info(
        "judge_finding_done",
        analysis_id=analysis_id,
        fingerprint=fingerprint,
        provenance=judgement.provenance.value,
        rejected=rejected,
    )
    return HandlerResult(
        "succeeded",
        {
            "analysis_id": analysis_id,
            "fingerprint": fingerprint,
            "provenance": judgement.provenance.value,
            "judgement": judgement.model_dump(mode="json"),
            "rejected": rejected,
            "preview": outcome.preview.model_dump(mode="json") if outcome.preview else None,
        },
    )
