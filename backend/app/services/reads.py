"""Read access to the artifacts of a finished analysis (API, worker persistence, renderers, comparison).

The API computes nothing that is not an artifact (Abschnitt 16.2); this service only locates and
deserializes artifacts of the HEAD snapshot (or HISTORY scope)."""

import fnmatch
from typing import TypeVar

from pydantic import BaseModel

from app.contracts.artifacts import spec_for
from app.domain.models.common import BinaryArtifact
from app.ports.artifacts import ArtifactStore
from app.ports.metadata import AnalysisRecord, ArtifactRecord, Metadata, NotFound

T = TypeVar("T", bound=BaseModel)


def head_snapshot_of(analysis: AnalysisRecord) -> str | None:
    """Snapshot under which HEAD artifacts are stored (repo: commit SHA; system: recorded in the summary)."""
    if analysis.summary and isinstance(analysis.summary.get("head_snapshot"), str):
        return str(analysis.summary["head_snapshot"])
    return analysis.commit_sha


class AnalysisArtifacts:
    def __init__(self, metadata: Metadata, store: ArtifactStore) -> None:
        self._m = metadata
        self._store = store

    def record(self, analysis: AnalysisRecord, key: str) -> ArtifactRecord | None:
        snapshot = head_snapshot_of(analysis)
        found = self._m.artifacts.get(analysis.id, snapshot, key) if snapshot else None
        return found or self._m.artifacts.get(analysis.id, None, key)

    def keys(self, analysis: AnalysisRecord, pattern: str = "*") -> tuple[str, ...]:
        snapshot = head_snapshot_of(analysis)
        keys = {
            r.key
            for r in self._m.artifacts.list_for_analysis(analysis.id)
            if r.snapshot_sha in (None, snapshot) and fnmatch.fnmatchcase(r.key, pattern)
        }
        return tuple(sorted(keys))

    def get(self, analysis: AnalysisRecord, key: str, model: type[T]) -> T:
        record = self.record(analysis, key)
        if record is None:
            raise NotFound(f"artifact {key!r} of analysis {analysis.id}")
        expected = spec_for(key).type
        if expected is not model and not issubclass(expected, model):
            raise TypeError(f"{key!r} is {expected.__name__}, not {model.__name__}")
        data = self._store.get(record.content_hash)
        if expected is BinaryArtifact:
            return model.model_validate({"media_type": record.media_type, "data": data})
        return model.model_validate_json(data)

    def maybe(self, analysis: AnalysisRecord, key: str, model: type[T]) -> T | None:
        try:
            return self.get(analysis, key, model)
        except NotFound:
            return None

    def raw(self, analysis: AnalysisRecord, key: str) -> tuple[bytes, ArtifactRecord]:
        record = self.record(analysis, key)
        if record is None:
            raise NotFound(f"artifact {key!r} of analysis {analysis.id}")
        return self._store.get(record.content_hash), record
