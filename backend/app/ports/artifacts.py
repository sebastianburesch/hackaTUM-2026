"""Artifact storage (content-addressed, Abschnitt 12.5 step 8) and the typed reader steps use."""

from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

MEDIA_JSON = "application/json"


@dataclass(frozen=True)
class StoredBlob:
    content_hash: str
    """sha256 of the *uncompressed* canonical bytes."""
    path: str
    """Store-relative path (``cas/<hash[:2]>/<hash>.json.gz``)."""
    size_bytes: int
    media_type: str


class ArtifactStore(Protocol):
    """CAS under ``/data/artifacts/cas/<sha256[:2]>/<sha256>.<ext>``; the ``artifacts`` table is the index."""

    def put(self, data: bytes, media_type: str) -> StoredBlob:
        """Store bytes (JSON is gzip-compressed deterministically). Idempotent."""
        ...

    def get(self, content_hash: str) -> bytes:
        """Uncompressed bytes (``KeyError`` if unknown)."""
        ...

    def describe(self, content_hash: str) -> StoredBlob | None:
        """Metadata of a stored blob, ``None`` if unknown (used for step-cache hits)."""
        ...


class MissingArtifact(KeyError):
    """A required input is not available (producer not applicable, failed optional step, …)."""


class UndeclaredInput(PermissionError):
    """A step read a key it did not declare in ``requires``/``optional_requires``/``snapshot_requires``."""


class ArtifactReader(Protocol):
    """Typed, contract-checked read access for steps (``ctx.inputs``)."""

    def get(self, key: str, model: type[T]) -> T:
        """Required input; raises ``MissingArtifact``."""
        ...

    def maybe(self, key: str, model: type[T]) -> T | None:
        """Optional input; ``None`` if not available."""
        ...

    def has(self, key: str) -> bool: ...

    def keys(self, pattern: str) -> tuple[str, ...]:
        """Available keys matching a glob (sorted)."""
        ...

    def glob(self, pattern: str, model: type[T]) -> dict[str, T]: ...

    def content_hash(self, key: str) -> str: ...

    def snapshots(self) -> tuple[str, ...]:
        """SHAs of all snapshots processed so far (oldest first)."""
        ...

    def at(self, snapshot_sha: str) -> "ArtifactReader":
        """Reader for another snapshot; only ``snapshot_requires`` keys are readable through it."""
        ...

    def raw(self, key: str) -> bytes:
        """Raw bytes of a binary artifact."""
        ...
