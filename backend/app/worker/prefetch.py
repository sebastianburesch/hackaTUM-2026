"""Blob prefetch for phase B (Abschnitt 12.5): locally, or – from ``blob_fanout_threshold`` uncached blobs on –
as ``parse_blobs`` child jobs that other workers take over. The parent job claims its own children while
waiting (no deadlock, no idle time) [POC: parse shards]."""

from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from app.bootstrap import Backend
from app.pipeline.blobs import BlobTask, run_blob_tasks
from app.worker.context import HandlerEnv, JobCancelled

CHILD_POLL_S = 1.0


class FanoutPrefetch:
    def __init__(self, backend: Backend, env: HandlerEnv, parent_job_id: str, mirror: Path) -> None:
        self._backend = backend
        self._env = env
        self._parent = parent_job_id
        self._mirror = mirror

    def __call__(self, tasks: Sequence[BlobTask]) -> None:
        backend = self._backend
        parse = backend.config.parse
        if len(tasks) < parse.blob_fanout_threshold:
            run_blob_tasks(
                tasks, backend.git(self._mirror), backend.languages, backend.blobs, parse.max_file_bytes
            )
            return
        mirror_name = self._mirror.name
        jobs = backend.metadata.jobs
        for start in range(0, len(tasks), parse.blob_batch_size):
            batch = tasks[start : start + parse.blob_batch_size]
            jobs.enqueue(
                "parse_blobs",
                {
                    "mirror": mirror_name,
                    "tasks": [asdict(t) for t in batch],
                    "max_file_bytes": parse.max_file_bytes,
                },
                parent_id=self._parent,
                priority=10,
            )
        self._env.log.info("blob_fanout", tasks=len(tasks), batches=-(-len(tasks) // parse.blob_batch_size))
        cancel = self._env.cancel_check(self._parent)
        while True:
            children = jobs.children(self._parent)
            pending = [c for c in children if c.type == "parse_blobs" and c.status in ("queued", "running")]
            if not pending:
                return
            if cancel():
                raise JobCancelled("cancelled while waiting for parse_blobs children")
            child = jobs.claim(self._env.worker_id, only_children_of=self._parent)
            if child is None:
                jobs.wait_for_new(CHILD_POLL_S)
                continue
            try:
                run_parse_blobs(backend, child.payload)
            except Exception as exc:
                jobs.complete(child.id, self._env.worker_id, "failed", error={"message": str(exc)[:500]})
            else:
                jobs.complete(child.id, self._env.worker_id, "succeeded")


def run_parse_blobs(backend: Backend, payload: dict[str, object]) -> tuple[int, int]:
    mirror_name = str(payload["mirror"])
    if "/" in mirror_name or "\\" in mirror_name or not mirror_name.endswith(".git"):
        raise ValueError(f"invalid mirror name {mirror_name!r}")
    mirror = backend.settings.repo_cache_dir / mirror_name
    raw_tasks = payload["tasks"]
    assert isinstance(raw_tasks, list)
    tasks = [BlobTask(**t) for t in raw_tasks]
    max_bytes = int(str(payload.get("max_file_bytes", backend.config.parse.max_file_bytes)))
    return run_blob_tasks(tasks, backend.git(mirror), backend.languages, backend.blobs, max_bytes)
