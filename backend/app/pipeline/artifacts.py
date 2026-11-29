"""Artifact writing (type and producer checks) and the contract-checked reader for steps."""

import fnmatch
from collections import OrderedDict
from collections.abc import Callable, Iterable
from typing import TypeVar

from pydantic import BaseModel

from app.contracts.artifacts import spec_for
from app.domain.canonical import canonical_json
from app.domain.models.common import BinaryArtifact
from app.ports.artifacts import MEDIA_JSON, ArtifactStore, MissingArtifact, UndeclaredInput
from app.ports.metadata import ArtifactIndex, ArtifactRecord

T = TypeVar("T", bound=BaseModel)

_MODEL_CACHE_SIZE = 96


class ArtifactContractError(TypeError):
    pass


def serialize_artifact(key: str, model: BaseModel) -> tuple[bytes, str]:
    spec = spec_for(key)
    if type(model) is not spec.type:
        raise ArtifactContractError(
            f"artifact {key!r} must be of type {spec.type.__name__}, got {type(model).__name__}"
        )
    if isinstance(model, BinaryArtifact):
        return model.data, model.media_type
    return canonical_json(model), MEDIA_JSON


def deserialize_artifact(key: str, data: bytes, media_type: str) -> BaseModel:
    spec = spec_for(key)
    if spec.type is BinaryArtifact:
        return BinaryArtifact(media_type=media_type, data=data)
    return spec.type.model_validate_json(data)


class RunArtifacts:
    """Artifacts of one analysis run: CAS-backed, indexed in the DB, plus an in-memory map and model cache."""

    def __init__(
        self,
        analysis_id: str,
        analysis_kind: str,
        store: ArtifactStore,
        index: ArtifactIndex,
        *,
        producer_of: Callable[[str], str] | None = None,
    ) -> None:
        """``producer_of`` maps a key to the step that must write it (``ExecutionPlan.producer_of``); without
        it the producer is not checked (test helpers that seed fixture artifacts)."""
        self._analysis_id = analysis_id
        self._kind = analysis_kind
        self._producer_of = producer_of
        self._store = store
        self._index = index
        self._records: dict[tuple[str | None, str], ArtifactRecord] = {}
        self._models: OrderedDict[str, BaseModel] = OrderedDict()
        self._snapshots: list[str] = []

    @property
    def analysis_id(self) -> str:
        return self._analysis_id

    def add_snapshot(self, sha: str) -> None:
        if sha not in self._snapshots:
            self._snapshots.append(sha)

    @property
    def snapshots(self) -> tuple[str, ...]:
        return tuple(self._snapshots)

    def write(
        self, snapshot_sha: str | None, key: str, model: BaseModel, producer_step: str
    ) -> ArtifactRecord:
        expected = self._producer_of(key) if self._producer_of is not None else producer_step
        if expected != producer_step:
            raise ArtifactContractError(f"{producer_step!r} may not write {key!r} (producer is {expected!r})")
        data, media_type = serialize_artifact(key, model)
        blob = self._store.put(data, media_type)
        record = ArtifactRecord(
            analysis_id=self._analysis_id,
            snapshot_sha=snapshot_sha,
            key=key,
            content_hash=blob.content_hash,
            path=blob.path,
            size_bytes=blob.size_bytes,
            media_type=media_type,
        )
        self._index.put(record)
        self._records[(snapshot_sha, key)] = record
        self._remember(blob.content_hash, model)
        return record

    def register(self, record: ArtifactRecord) -> None:
        """Re-use an output (step-cache hit): index it for this analysis without re-writing the blob."""
        stored = ArtifactRecord(
            analysis_id=self._analysis_id,
            snapshot_sha=record.snapshot_sha,
            key=record.key,
            content_hash=record.content_hash,
            path=record.path,
            size_bytes=record.size_bytes,
            media_type=record.media_type,
        )
        self._index.put(stored)
        self._records[(stored.snapshot_sha, stored.key)] = stored

    def lookup(self, snapshot_sha: str | None, key: str) -> ArtifactRecord | None:
        return self._records.get((snapshot_sha, key)) or self._records.get((None, key))

    def keys(self, snapshot_sha: str | None, pattern: str) -> tuple[str, ...]:
        found = {
            key
            for (snap, key) in self._records
            if (snap == snapshot_sha or snap is None) and fnmatch.fnmatchcase(key, pattern)
        }
        return tuple(sorted(found))

    def records(self) -> tuple[ArtifactRecord, ...]:
        return tuple(self._records[k] for k in sorted(self._records, key=lambda k: (k[0] or "", k[1])))

    def load(self, record: ArtifactRecord) -> BaseModel:
        cached = self._models.get(record.content_hash)
        if cached is not None and type(cached) is spec_for(record.key).type:
            self._models.move_to_end(record.content_hash)
            return cached
        model = deserialize_artifact(record.key, self._store.get(record.content_hash), record.media_type)
        self._remember(record.content_hash, model)
        return model

    def raw(self, record: ArtifactRecord) -> bytes:
        return self._store.get(record.content_hash)

    def _remember(self, content_hash: str, model: BaseModel) -> None:
        self._models[content_hash] = model
        self._models.move_to_end(content_hash)
        while len(self._models) > _MODEL_CACHE_SIZE:
            self._models.popitem(last=False)


def _allowed(key: str, patterns: Iterable[str]) -> bool:
    return any(key == p or fnmatch.fnmatchcase(key, p) for p in patterns)


class ScopedReader:
    """``ctx.inputs``: only keys the step declared may be read (``UndeclaredInput`` otherwise)."""

    def __init__(
        self,
        artifacts: RunArtifacts,
        snapshot_sha: str | None,
        allowed: tuple[str, ...],
        snapshot_allowed: tuple[str, ...],
        step_id: str,
    ) -> None:
        self._artifacts = artifacts
        self._snapshot = snapshot_sha
        self._allowed = allowed
        self._snapshot_allowed = snapshot_allowed
        self._step_id = step_id

    def _check(self, key: str) -> None:
        if not _allowed(key, self._allowed):
            raise UndeclaredInput(f"step {self._step_id} read undeclared input {key!r}")

    def _record(self, key: str) -> ArtifactRecord | None:
        self._check(key)
        return self._artifacts.lookup(self._snapshot, key)

    def get(self, key: str, model: type[T]) -> T:
        record = self._record(key)
        if record is None:
            raise MissingArtifact(f"required input {key!r} is not available for step {self._step_id}")
        loaded = self._artifacts.load(record)
        if not isinstance(loaded, model):
            raise ArtifactContractError(f"{key!r} is {type(loaded).__name__}, not {model.__name__}")
        return loaded

    def maybe(self, key: str, model: type[T]) -> T | None:
        record = self._record(key)
        if record is None:
            return None
        loaded = self._artifacts.load(record)
        if not isinstance(loaded, model):
            raise ArtifactContractError(f"{key!r} is {type(loaded).__name__}, not {model.__name__}")
        return loaded

    def has(self, key: str) -> bool:
        return self._record(key) is not None

    def keys(self, pattern: str) -> tuple[str, ...]:
        return tuple(k for k in self._artifacts.keys(self._snapshot, pattern) if _allowed(k, self._allowed))

    def glob(self, pattern: str, model: type[T]) -> dict[str, T]:
        return {key: self.get(key, model) for key in self.keys(pattern)}

    def content_hash(self, key: str) -> str:
        record = self._record(key)
        if record is None:
            raise MissingArtifact(key)
        return record.content_hash

    def snapshots(self) -> tuple[str, ...]:
        return self._artifacts.snapshots

    def at(self, snapshot_sha: str) -> "ScopedReader":
        if snapshot_sha not in self._artifacts.snapshots:
            raise MissingArtifact(f"snapshot {snapshot_sha} was not processed")
        return ScopedReader(self._artifacts, snapshot_sha, self._snapshot_allowed, (), self._step_id)

    def raw(self, key: str) -> bytes:
        record = self._record(key)
        if record is None:
            raise MissingArtifact(key)
        return self._artifacts.raw(record)


class StoredAnalysisReader:
    """Read-only reader over the stored HEAD artifacts of ANOTHER analysis (system analyses: ``system.merge``
    reads the repo analyses through ``ctx.system_inputs``)."""

    def __init__(
        self, index: ArtifactIndex, store: ArtifactStore, analysis_id: str, head_snapshot: str | None
    ) -> None:
        self._index = index
        self._store = store
        self._analysis_id = analysis_id
        self._head = head_snapshot

    def _record(self, key: str) -> ArtifactRecord | None:
        found = self._index.get(self._analysis_id, self._head, key) if self._head else None
        return found or self._index.get(self._analysis_id, None, key)

    def get(self, key: str, model: type[T]) -> T:
        found = self.maybe(key, model)
        if found is None:
            raise MissingArtifact(f"{key!r} not stored for analysis {self._analysis_id}")
        return found

    def maybe(self, key: str, model: type[T]) -> T | None:
        record = self._record(key)
        if record is None:
            return None
        loaded = deserialize_artifact(key, self._store.get(record.content_hash), record.media_type)
        if not isinstance(loaded, model):
            raise ArtifactContractError(f"{key!r} is {type(loaded).__name__}, not {model.__name__}")
        return loaded

    def has(self, key: str) -> bool:
        return self._record(key) is not None

    def keys(self, pattern: str) -> tuple[str, ...]:
        return tuple(
            sorted(
                {
                    r.key
                    for r in self._index.list_for_analysis(self._analysis_id)
                    if r.snapshot_sha in (None, self._head) and fnmatch.fnmatchcase(r.key, pattern)
                }
            )
        )

    def glob(self, pattern: str, model: type[T]) -> dict[str, T]:
        return {key: self.get(key, model) for key in self.keys(pattern)}

    def content_hash(self, key: str) -> str:
        record = self._record(key)
        if record is None:
            raise MissingArtifact(key)
        return record.content_hash

    def snapshots(self) -> tuple[str, ...]:
        return (self._head,) if self._head else ()

    def at(self, snapshot_sha: str) -> "StoredAnalysisReader":
        return StoredAnalysisReader(self._index, self._store, self._analysis_id, snapshot_sha)

    def raw(self, key: str) -> bytes:
        record = self._record(key)
        if record is None:
            raise MissingArtifact(key)
        return self._store.get(record.content_hash)
