"""Worker handler ``export_sarif`` – owned by EX-02. Delegates to the backbone export flow with the module's renderers."""

from app.ports.metadata import JobRecord
from app.renderers.sarif import RENDERERS
from app.worker.context import HandlerEnv, HandlerResult
from app.worker.handlers.exporting import run_export


def handle(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    return run_export(job, env, RENDERERS)
