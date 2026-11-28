"""Worker handler ``export_sarif`` – owned by EX-02.

Loads the findings of the analysis and the rule catalogue and delegates to the backbone export flow with a
``SarifRenderer`` bound to them (renderers never touch the database)."""

from app.contracts.artifacts import Key
from app.domain.models.findings import FindingList
from app.domain.models.views import RuleSummary
from app.ports.metadata import JobRecord
from app.renderers.sarif import SarifContext, SarifRenderer
from app.worker.context import HandlerEnv, HandlerResult
from app.worker.handlers.exporting import run_export


def load_context(job: JobRecord, env: HandlerEnv) -> SarifContext:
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


def handle(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    return run_export(job, env, (SarifRenderer(load_context(job, env)),))
