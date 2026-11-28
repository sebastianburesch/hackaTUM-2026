"""Content-addressed artifact store (Abschnitt 12.5 step 8): ``cas/<sha256[:2]>/<sha256>.<ext>``.

JSON is stored gzip-compressed with ``mtime=0``; the hash is over the *uncompressed* bytes. Writes are atomic
(unique temp file in the same directory, then ``os.replace``) [MVP: ``store._write_atomic``].
"""

import contextlib
import gzip
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

from app.domain.canonical import gzip_deterministic, sha256_bytes
from app.ports.artifacts import MEDIA_JSON, StoredBlob

_EXTENSIONS = {
    MEDIA_JSON: ".json.gz",
    "application/vnd.apache.parquet": ".parquet",
    "image/png": ".png",
}
_MEDIA_OF_EXT = {ext: media for media, ext in _EXTENSIONS.items()}
_FALLBACK_EXT = ".bin"


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class FilesystemArtifactStore:
    def __init__(self, root: Path) -> None:
        self._root = root
        root.mkdir(parents=True, exist_ok=True)

    def _relative(self, content_hash: str, media_type: str) -> str:
        ext = _EXTENSIONS.get(media_type, _FALLBACK_EXT)
        return f"cas/{content_hash[:2]}/{content_hash}{ext}"

    def put(self, data: bytes, media_type: str) -> StoredBlob:
        content_hash = sha256_bytes(data)
        relative = self._relative(content_hash, media_type)
        path = self._root / relative
        if not path.exists():
            payload = gzip_deterministic(data) if media_type == MEDIA_JSON else data
            write_atomic(path, payload)
            if relative.endswith(_FALLBACK_EXT):
                write_atomic(path.with_suffix(".media"), media_type.encode())
        return StoredBlob(
            content_hash=content_hash, path=relative, size_bytes=len(data), media_type=media_type
        )

    def _find(self, content_hash: str) -> tuple[Path, str] | None:
        if len(content_hash) != 64 or any(c not in "0123456789abcdef" for c in content_hash):
            return None
        directory = self._root / "cas" / content_hash[:2]
        for ext, media in _MEDIA_OF_EXT.items():
            candidate = directory / f"{content_hash}{ext}"
            if candidate.exists():
                return candidate, media
        fallback = directory / f"{content_hash}{_FALLBACK_EXT}"
        if fallback.exists():
            media_file = fallback.with_suffix(".media")
            media = media_file.read_text() if media_file.exists() else "application/octet-stream"
            return fallback, media
        return None

    def get(self, content_hash: str) -> bytes:
        found = self._find(content_hash)
        if found is None:
            raise KeyError(content_hash)
        path, media = found
        raw = path.read_bytes()
        return gzip.decompress(raw) if media == MEDIA_JSON else raw

    def describe(self, content_hash: str) -> StoredBlob | None:
        found = self._find(content_hash)
        if found is None:
            return None
        path, media = found
        size = len(self.get(content_hash)) if media == MEDIA_JSON else path.stat().st_size
        return StoredBlob(
            content_hash=content_hash,
            path=path.relative_to(self._root).as_posix(),
            size_bytes=size,
            media_type=media,
        )

    def absolute(self, relative: str) -> Path:
        """Absolute path of a stored blob (for downloads); refuses paths outside the store."""
        path = (self._root / relative).resolve()
        if self._root.resolve() not in path.parents:
            raise PermissionError(relative)
        return path


class FilesystemBlobCache:
    """Parse results per blob (Abschnitt 10 ``blob_cache``): ``blob-cache/<key[:2]>/<key>.json.gz``.

    ``on_put`` lets the composition root record the entry in the ``blob_cache`` table (for LRU cleanup)."""

    def __init__(self, root: Path, on_put: Callable[[str, str, str], None] | None = None) -> None:
        self._root = root
        self._on_put = on_put
        root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError(f"invalid blob cache key {key!r}")
        return self._root / key[:2] / f"{key}.json.gz"

    def get(self, key: str) -> bytes | None:
        path = self._path(key)
        if not path.exists():
            return None
        with contextlib.suppress(OSError):
            os.utime(path)
        return gzip.decompress(path.read_bytes())

    def put(self, key: str, plugin_id: str, data: bytes) -> None:
        path = self._path(key)
        if not path.exists():
            write_atomic(path, gzip_deterministic(data))
        if self._on_put is not None:
            self._on_put(key, plugin_id, sha256_bytes(data))
