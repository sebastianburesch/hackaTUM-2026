"""Worker handler ``judge_finding`` – owned by BE-23 (LLM judgement on demand for a finding outside the top-K).
Shell: until BE-23 delivers, the job fails with ``not_implemented`` and the UI keeps showing the text block."""

from app.ports.metadata import JobRecord
from app.worker.context import HandlerEnv, HandlerResult, PermanentJobError


def handle(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    raise PermanentJobError("BE-23 (judge_finding) is not implemented yet", "not_implemented")
