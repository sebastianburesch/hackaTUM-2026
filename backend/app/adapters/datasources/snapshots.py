"""``DataSnapshotPort`` (Abschnitt 9.7, 13.4): every external response is fetched once per analysis, stored as
data snapshot (content, hash, fetch date) and returned identically afterwards. ``OFFLINE_MODE`` → gap."""

import hashlib
import threading
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from pydantic import BaseModel

from app.contracts.plugins import DataSource
from app.domain.canonical import canonical_json, sha256_bytes
from app.ports.artifacts import ArtifactStore
from app.ports.metadata import DataSnapshotRecord, DataSnapshotRepository
from app.ports.services import DataSnapshot, DataUnavailable


class SnapshottingDataPort:
    def __init__(
        self,
        sources: Mapping[str, DataSource],
        store: ArtifactStore,
        repository: DataSnapshotRepository,
        *,
        offline: bool,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sources = dict(sources)
        self._store = store
        self._repository = repository
        self._offline = offline
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: dict[str, DataSnapshot] = {}

    def get(self, source_id: str, query: BaseModel) -> DataSnapshot:
        cache_key = hashlib.sha256(source_id.encode() + b"\0" + canonical_json(query)).hexdigest()
        with self._lock:
            cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        if self._offline:
            raise DataUnavailable(f"OFFLINE_MODE: {source_id} is not fetched")
        source = self._sources.get(source_id)
        if source is None:
            raise DataUnavailable(f"data source {source_id!r} is not configured")
        try:
            content = source.fetch(query)
        except Exception as exc:
            raise DataUnavailable(f"{source_id} failed: {type(exc).__name__}") from exc
        blob = self._store.put(content, "application/octet-stream")
        snapshot = DataSnapshot(
            id=str(uuid.uuid4()),
            source=source_id,
            fetched_at=self._clock(),
            content_hash=sha256_bytes(content),
            content=content,
        )
        self._repository.put(
            DataSnapshotRecord(
                id=snapshot.id,
                source=source_id,
                fetched_at=snapshot.fetched_at,
                content_hash=snapshot.content_hash,
                path=blob.path,
                meta={"query_hash": cache_key},
            )
        )
        with self._lock:
            self._cache[cache_key] = snapshot
        return snapshot

    def used(self) -> tuple[DataSnapshot, ...]:
        with self._lock:
            return tuple(sorted(self._cache.values(), key=lambda s: (s.source, s.content_hash)))
