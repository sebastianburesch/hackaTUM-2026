"""Reader for the hand-built fixture artifacts under ``tests/fixtures/artifacts/<set>/`` (written by
``tests/fixtures/build_artifacts.py``).

File layout per fixture set: ``<key>.json`` (key URL-quoted, ``/`` kept as directory separator), binary keys
as ``<key>.bin``, optional per-snapshot overrides under ``snapshots/<sha>/``.
"""

import fnmatch
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote

from pydantic import BaseModel

from app.contracts.artifacts import spec_for
from app.domain.models.common import BinaryArtifact


def key_to_filename(key: str) -> str:
    spec = spec_for(key)
    suffix = ".bin" if spec.type is BinaryArtifact else ".json"
    return quote(key, safe="/.-_") + suffix


def filename_to_key(relative: str) -> str:
    for suffix in (".json", ".bin"):
        if relative.endswith(suffix):
            return unquote(relative[: -len(suffix)])
    raise ValueError(f"not a fixture artifact file: {relative!r}")


class MissingFixture(FileNotFoundError):
    pass


@dataclass(frozen=True)
class FixtureSource:
    root: Path
    """``backend/tests/fixtures/artifacts``."""
    fixture_set: str

    @property
    def directory(self) -> Path:
        return self.root / self.fixture_set

    def path_for(self, key: str, snapshot_sha: str | None) -> Path | None:
        name = key_to_filename(key)
        if snapshot_sha:
            override = self.directory / "snapshots" / snapshot_sha / name
            if override.exists():
                return override
        default = self.directory / name
        return default if default.exists() else None

    def load(self, key: str, snapshot_sha: str | None) -> BaseModel:
        path = self.path_for(key, snapshot_sha)
        if path is None:
            raise MissingFixture(f"fixture set {self.fixture_set!r} has no artifact for {key!r}")
        spec = spec_for(key)
        if spec.type is BinaryArtifact:
            media = "application/vnd.apache.parquet" if key == "export.metrics_parquet" else "image/png"
            return BinaryArtifact(media_type=media, data=path.read_bytes())
        return spec.type.model_validate_json(path.read_bytes())

    def keys_matching(self, pattern: str) -> tuple[str, ...]:
        if not self.directory.exists():
            return ()
        keys = []
        for path in self.directory.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(self.directory).as_posix()
            if relative.startswith("snapshots/"):
                continue
            try:
                key = filename_to_key(relative)
            except ValueError:
                continue
            if fnmatch.fnmatchcase(key, pattern):
                keys.append(key)
        return tuple(sorted(keys))
