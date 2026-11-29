"""Worker loop (Abschnitt 12.8): one job per container at a time, ``LISTEN jobs_new`` with 5 s polling fallback,
heartbeat thread (10 s), reaper (30 s, stale after 90 s), SIGTERM → finish the current step, re-queue the job
without counting the attempt."""

import signal
import threading
import time
import traceback
from collections.abc import Mapping
from types import FrameType

import structlog

from app.bootstrap import Backend
from app.ports.metadata import JobRecord
from app.ports.services import ProgressEvent
from app.worker.context import (
    HandlerEnv,
    HandlerResult,
    JobCancelled,
    JobHandler,
    PermanentJobError,
    ShutdownRequested,
)

log = structlog.get_logger("worker")


class Worker:
    def __init__(self, backend: Backend, handlers: Mapping[str, JobHandler]) -> None:
        self.backend = backend
        self.handlers = dict(handlers)
        self.worker_id = backend.worker_id
        self.shutdown = threading.Event()
        self._current: JobRecord | None = None
        self._lock = threading.Lock()

    # --- lifecycle --------------------------------------------------------------------------------------
    def install_signal_handlers(self) -> None:
        def on_term(signum: int, _frame: FrameType | None) -> None:
            log.info("shutdown_requested", signal=signum, job=self._current.id if self._current else None)
            self.shutdown.set()

        signal.signal(signal.SIGTERM, on_term)
        signal.signal(signal.SIGINT, on_term)

    def start_background_threads(self) -> None:
        settings = self.backend.settings
        threading.Thread(
            target=self._heartbeat_loop, args=(settings.heartbeat_interval_s,), name="heartbeat", daemon=True
        ).start()
        threading.Thread(
            target=self._reaper_loop,
            args=(settings.reaper_interval_s, settings.stale_after_s),
            name="reaper",
            daemon=True,
        ).start()

    def startup_cleanup(self) -> None:
        removed_ws = self.backend.cleanup_orphaned_workspaces()
        if removed_ws:
            log.info("workspaces_removed", count=removed_ws)
        removed = self.backend.mirrors.expire(self.backend.settings.repo_cache_ttl_days)
        if removed:
            log.info("mirrors_expired", count=len(removed))

    def run_forever(self) -> None:
        log.info("worker_started", worker_id=self.worker_id, handlers=sorted(self.handlers))
        while not self.shutdown.is_set():
            if not self.run_once():
                self.backend.metadata.jobs.wait_for_new(self.backend.settings.poll_interval_s)
        log.info("worker_stopped", worker_id=self.worker_id)

    # --- one job ----------------------------------------------------------------------------------------
    def run_once(self) -> bool:
        jobs = self.backend.metadata.jobs
        job = jobs.claim(self.worker_id)
        if job is None:
            return False
        with self._lock:
            self._current = job
        bound = log.bind(job_id=job.id, job_type=job.type, attempt=job.attempts)
        bound.info("job_claimed")
        handler = self.handlers.get(job.type)
        env = HandlerEnv(
            backend=self.backend,
            worker_id=self.worker_id,
            log=bound,
            shutdown=self.shutdown,
            deadline_monotonic=time.monotonic() + self.backend.settings.job_timeout_min * 60,
        )
        try:
            if handler is None:
                raise PermanentJobError(f"no handler for job type {job.type!r}", "no_handler")
            result: HandlerResult = handler(job, env)
            jobs.complete(job.id, self.worker_id, result.status, result_ref=result.result_ref)  # type: ignore[arg-type]
            bound.info("job_finished", status=result.status)
        except ShutdownRequested:
            jobs.release(job.id, self.worker_id)
            bound.info("job_released_on_shutdown")
        except JobCancelled:
            jobs.complete(job.id, self.worker_id, "cancelled")
            bound.info("job_cancelled")
        except PermanentJobError as exc:
            jobs.complete(
                job.id,
                self.worker_id,
                "failed",
                error={"code": exc.code, "message": str(exc)[:2000], "permanent": True, **exc.details},
            )
            bound.warning("job_failed", code=exc.code, error=str(exc)[:500])
            self.finalize_if_failed(job.id)
        except Exception as exc:
            jobs.complete(
                job.id,
                self.worker_id,
                "failed",
                error={
                    "code": "error",
                    "message": f"{type(exc).__name__}: {exc}"[:2000],
                    "trace": traceback.format_exc()[-4000:],
                },
            )
            bound.exception("job_error")
            self.finalize_if_failed(job.id)
        finally:
            with self._lock:
                self._current = None
        return True

    def finalize_if_failed(self, job_id: str) -> None:
        """A job that failed for good (no retry left, permanent error, reaped too often) must not leave its
        analysis in ``queued``/``running``: mark it failed and tell SSE clients, so the UI never waits forever."""
        meta = self.backend.metadata
        try:
            job = meta.jobs.get(job_id)
            if job.status != "failed":
                return  # a retry is scheduled
            analysis_id = job.payload.get("analysis_id")
            if not analysis_id:
                return
            analysis = meta.analyses.get(str(analysis_id))
            if analysis.status in ("succeeded", "failed", "cancelled"):
                return
            error = job.error or {}
            detail = {
                "reason": str(error.get("code") or error.get("reason") or "job_failed"),
                "message": str(error.get("message", ""))[:500],
                "job_id": job_id,
            }
            meta.analyses.set_status(analysis.id, "failed", detail)
            self.backend.progress.emit(ProgressEvent(analysis.id, "failed", dict(detail)))
            log.warning("analysis_failed", analysis_id=analysis.id, job_id=job_id, reason=detail["reason"])
        except Exception:
            log.exception("finalize_failed", job_id=job_id)

    # --- background ---------------------------------------------------------------------------------------
    def _heartbeat_loop(self, interval: int) -> None:
        while True:
            time.sleep(interval)
            with self._lock:
                current = self._current
            if current is not None:
                try:
                    self.backend.metadata.jobs.heartbeat(current.id, self.worker_id)
                except Exception:
                    log.exception("heartbeat_failed", job_id=current.id)

    def _reaper_loop(self, interval: int, stale_after: int) -> None:
        while True:
            time.sleep(interval)
            try:
                reaped = self.backend.metadata.jobs.reap(stale_after)
                if reaped:
                    log.warning("jobs_reaped", jobs=list(reaped))
                    for job_id in reaped:
                        self.finalize_if_failed(job_id)
            except Exception:
                log.exception("reaper_failed")
