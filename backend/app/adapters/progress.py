"""Progress reporting (Abschnitt 12.5 step 6) and the feed the API streams via SSE.

- ``PgProgress`` broadcasts with ``NOTIFY progress`` (``step_runs`` are written by the runner itself);
  ``PgProgressFeed`` LISTENs and fans events out to SSE subscribers.
- ``BroadcastProgress`` is the in-memory equivalent (tests, fixture export) and implements both sides.
"""

import json
import queue
import threading
from collections import defaultdict
from collections.abc import Callable, Iterator
from typing import Any

import psycopg

from app.ports.services import ProgressEvent


def _has_more(events: dict[str, list[dict[str, Any]]], analysis_id: str, seen: int) -> Callable[[], bool]:
    return lambda: len(events.get(analysis_id, [])) > seen


class BroadcastProgress:
    def __init__(self, keep: int = 5000) -> None:
        self._lock = threading.Condition()
        self._events: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._keep = keep

    def emit(self, event: ProgressEvent) -> None:
        with self._lock:
            bucket = self._events[event.analysis_id]
            bucket.append({"event": event.event, "data": event.data, "seq": len(bucket)})
            if len(bucket) > self._keep:
                del bucket[: len(bucket) - self._keep]
            self._lock.notify_all()

    def history(self, analysis_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._events.get(analysis_id, []))

    def subscribe(self, analysis_id: str, timeout_s: float) -> Iterator[dict[str, Any]]:
        """Yield new events of ``analysis_id`` until ``timeout_s`` passes without any event."""
        seen = len(self.history(analysis_id))
        while True:
            with self._lock:
                got = self._lock.wait_for(_has_more(self._events, analysis_id, seen), timeout=timeout_s)
                if not got:
                    return
                new = self._events[analysis_id][seen:]
                seen = len(self._events[analysis_id])
            yield from new


class PgProgress:
    def __init__(self, notifier: Any) -> None:
        self._notifier = notifier

    def emit(self, event: ProgressEvent) -> None:
        self._notifier.notify(
            "progress", {"analysis_id": event.analysis_id, "event": event.event, **event.data}
        )


class PgProgressFeed:
    """One LISTEN connection per API process; subscribers get their own queue."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._subscribers: dict[str, list[queue.Queue[dict[str, Any]]]] = defaultdict(list)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def _ensure_listener(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._listen, name="progress-listener", daemon=True)
            self._thread.start()

    def _listen(self) -> None:
        while True:
            try:
                with psycopg.connect(self._dsn, autocommit=True) as conn:
                    conn.execute("LISTEN progress")
                    for notify in conn.notifies():
                        try:
                            payload = json.loads(notify.payload)
                        except json.JSONDecodeError:
                            continue
                        analysis_id = payload.pop("analysis_id", None)
                        event = payload.pop("event", "message")
                        with self._lock:
                            targets = list(self._subscribers.get(str(analysis_id), []))
                        for target in targets:
                            target.put({"event": event, "data": payload})
            except psycopg.Error:
                threading.Event().wait(2.0)

    def subscribe(self, analysis_id: str, timeout_s: float) -> Iterator[dict[str, Any]]:
        self._ensure_listener()
        inbox: queue.Queue[dict[str, Any]] = queue.Queue()
        with self._lock:
            self._subscribers[analysis_id].append(inbox)
        try:
            while True:
                try:
                    yield inbox.get(timeout=timeout_s)
                except queue.Empty:
                    return
        finally:
            with self._lock:
                self._subscribers[analysis_id].remove(inbox)
