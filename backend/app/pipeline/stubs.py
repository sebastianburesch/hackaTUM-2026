"""Fixture stub steps (Abschnitt 12.3): until a module delivers its real step, a ``FixtureStubStep`` with the
same declaration emits the hand-built fixture artifacts of ``tests/fixtures/artifacts/<set>/``.

File layout per fixture set: ``<key>.json`` (key URL-quoted, ``/`` kept as directory separator), binary keys
as ``<key>.bin``, optional per-snapshot overrides under ``snapshots/<sha>/``.
"""

import fnmatch
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar
from urllib.parse import quote, unquote

from pydantic import BaseModel, ConfigDict

from app.contracts.artifacts import spec_for
from app.contracts.steps import StepSpec
from app.domain.models.common import BinaryArtifact
from app.pipeline.context import StepContext
from app.pipeline.step import PipelineStep, StepParams, StepResult

STUB_VERSION = "stub-1"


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


class StubParams(StepParams):
    """Stubs accept the module's parameters from ``pipeline.yaml`` without knowing their schema."""

    model_config = ConfigDict(frozen=True, extra="allow")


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


def make_stub_step(spec: StepSpec, source: FixtureSource) -> type[PipelineStep]:
    """Create a stub class with exactly the declaration of ``spec``."""

    class FixtureStubStep(PipelineStep):
        id: ClassVar[str] = spec.id
        module_id: ClassVar[str] = spec.module_id
        stage = spec.stage
        scope = spec.scope
        version: ClassVar[str] = STUB_VERSION
        requires: ClassVar[tuple[str, ...]] = spec.requires
        optional_requires: ClassVar[tuple[str, ...]] = spec.optional_requires
        snapshot_requires: ClassVar[tuple[str, ...]] = spec.snapshot_requires
        provides: ClassVar[tuple[str, ...]] = spec.provides
        optional: ClassVar[bool] = spec.optional
        analysis_kinds: ClassVar[frozenset[str]] = spec.analysis_kinds
        is_stub: ClassVar[bool] = True
        Params = StubParams
        fixture: ClassVar[FixtureSource] = source

        def run(self, ctx: StepContext, params: StepParams) -> StepResult:
            snapshot = None if ctx.snapshot.is_head else ctx.snapshot.sha
            artifacts: dict[str, BaseModel] = {}
            for key in spec.provides:
                if "*" in key:
                    for concrete in source.keys_matching(key):
                        artifacts[concrete] = source.load(concrete, snapshot)
                else:
                    artifacts[key] = source.load(key, snapshot)
            return StepResult(artifacts=artifacts, message=f"stub:{source.fixture_set}")

    FixtureStubStep.__name__ = f"FixtureStub_{spec.id.replace('.', '_')}"
    FixtureStubStep.__qualname__ = FixtureStubStep.__name__
    return FixtureStubStep
