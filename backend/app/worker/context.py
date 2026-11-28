"""Handler contract for job types (Abschnitt 12.8)."""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from structlog.typing import FilteringBoundLogger

from app.bootstrap import Backend
from app.ports.metadata import JobRecord


class PermanentJobError(RuntimeError):
    """Deterministic failure (invalid input, step failure, not implemented): no retry."""

    def __init__(self, message: str, code: str = "failed", details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}


class JobCancelled(RuntimeError):
    pass


class ShutdownRequested(RuntimeError):
    """SIGTERM: the current step finished; the job goes back to ``queued`` without counting the attempt."""


@dataclass
class HandlerEnv:
    backend: Backend
    worker_id: str
    log: FilteringBoundLogger
    shutdown: threading.Event
    deadline_monotonic: float

    def cancel_check(self, job_id: str) -> Callable[[], bool]:
        jobs = self.backend.metadata.jobs

        def check() -> bool:
            return self.shutdown.is_set() or jobs.is_cancel_requested(job_id)

        return check


@dataclass(frozen=True)
class HandlerResult:
    status: str = "succeeded"
    result_ref: dict[str, Any] = field(default_factory=dict)


class JobHandler(Protocol):
    def __call__(self, job: JobRecord, env: HandlerEnv) -> HandlerResult: ...
