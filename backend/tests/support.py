"""Test helpers for module agents (Abschnitt 18.2).

    from tests.support import fixture_inputs, make_context

    inputs = fixture_inputs("layered-java", keys=["model.graph", "model.modules"])
    graph = inputs.get("model.graph", CodeGraph)

``fixture_inputs`` returns a contract-checked ``ArtifactReader`` over the fixture artifacts: reading a key that is
not listed in ``keys`` raises ``UndeclaredInput`` exactly like in the pipeline. ``make_context`` builds a full
``StepContext`` for unit-testing a step in isolation (null LLM, recorded/no tools, fixture links).
"""

import tempfile
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

import structlog
from pydantic import BaseModel

from app.adapters.filesystem.cas import FilesystemArtifactStore, FilesystemBlobCache
from app.adapters.links.providers import RepoLinkProvider, RepoLocation
from app.adapters.llm.client import NullLlmClient
from app.adapters.memory.metadata import memory_metadata
from app.adapters.progress import BroadcastProgress
from app.contracts.artifacts import Key
from app.domain.determinism import HeadClock, step_seed
from app.domain.models.history import RepoHead
from app.domain.models.timeline import SnapshotRef
from app.pipeline.artifacts import RunArtifacts, ScopedReader
from app.pipeline.context import AnalysisRef, RunInfo, StepContext
from app.pipeline.findings import FindingBuilderFactory
from app.pipeline.language import LanguageRegistry
from app.pipeline.registry import StepRegistry
from app.pipeline.rules import load_non_production_filter, load_rule_catalog
from app.pipeline.step import PipelineStep
from app.ports.services import DataSnapshot, DataUnavailable
from app.ports.tools import ToolInvocation, ToolName, ToolNotAvailable, ToolOutput, ToolRunner
from app.steps import all_steps
from tests.fixtures.artifact_source import FixtureSource

BACKEND_DIR = Path(__file__).resolve().parents[1]
FIXTURE_ARTIFACTS = BACKEND_DIR / "tests" / "fixtures" / "artifacts"
RULES_DIR = BACKEND_DIR / "rules"
FIXTURE_SETS = ("layered-java", "fullstack-backend", "fullstack-frontend", "fullstack-system")


@cache
def step_registry() -> StepRegistry:
    """The registry of all real steps (validated once per test session)."""
    return StepRegistry(all_steps())


def producer_of(key: str, kind: str) -> str:
    """Step ID that produces ``key`` in analyses of ``kind`` (derived from the step classes)."""
    return step_registry().producer_of(key, kind)


class NoTools:
    """ToolRunner without any installed tool (steps become ``not_applicable``)."""

    def version(self, tool: ToolName) -> str | None:
        return None

    def run(self, inv: ToolInvocation) -> ToolOutput:
        raise ToolNotAvailable(inv.tool)


class OfflineData:
    def get(self, source_id: str, query: BaseModel) -> DataSnapshot:
        raise DataUnavailable("tests run offline")

    def used(self) -> tuple[DataSnapshot, ...]:
        return ()


def load_fixture_artifacts(fixture_set: str, keys: Iterable[str]) -> dict[str, BaseModel]:
    source = FixtureSource(FIXTURE_ARTIFACTS, fixture_set)
    result: dict[str, BaseModel] = {}
    for key in keys:
        concrete = source.keys_matching(key) if "*" in key else (key,)
        for k in concrete:
            result[k] = source.load(k, None)
    return result


def _fixture_run(
    fixture_set: str, keys: Iterable[str], root: Path, extra: Mapping[str, BaseModel] | None = None
) -> tuple[RunArtifacts, RepoHead]:
    kind = "system" if fixture_set.endswith("system") else "repo"
    store = FilesystemArtifactStore(root / "artifacts")
    artifacts = RunArtifacts("fixture", kind, store, memory_metadata().artifacts)
    head = load_fixture_artifacts(fixture_set, [Key.REPO_HEAD])[Key.REPO_HEAD]
    assert isinstance(head, RepoHead)
    artifacts.add_snapshot(head.sha)
    loaded = load_fixture_artifacts(fixture_set, [k for k in keys if _exists(fixture_set, k)])
    loaded.update(extra or {})
    for key, model in loaded.items():
        artifacts.write(head.sha, key, model, producer_of(key, kind))
    return artifacts, head


def fixture_inputs(fixture_set: str, keys: Iterable[str], *, tmp: Path | None = None) -> ScopedReader:
    """Contract-checked reader over the fixture artifacts of ``fixture_set`` (only ``keys`` are readable)."""
    wanted = tuple(keys)
    artifacts, head = _fixture_run(
        fixture_set, wanted, tmp or Path(tempfile.mkdtemp(prefix="reposcope-fixture-"))
    )
    return ScopedReader(artifacts, head.sha, wanted, (), "test")


def make_context(
    step: PipelineStep,
    fixture_set: str = "layered-java",
    *,
    workdir: Path | None = None,
    tools: ToolRunner | None = None,
    tmp: Path | None = None,
    extra_inputs: Mapping[str, BaseModel] | None = None,
) -> StepContext:
    """A ``StepContext`` for unit tests: inputs from the fixture set (declared keys of ``step`` only)."""
    root = tmp or Path(tempfile.mkdtemp(prefix="reposcope-step-"))
    declared = tuple(step.requires) + tuple(step.optional_requires)
    artifacts, head = _fixture_run(fixture_set, declared, root, extra_inputs)
    reader = ScopedReader(artifacts, head.sha, declared, tuple(step.snapshot_requires), step.id)
    rules = load_rule_catalog(RULES_DIR)
    kind = "system" if fixture_set.endswith("system") else "repo"
    (root / "scratch").mkdir(parents=True, exist_ok=True)
    return StepContext(
        analysis=AnalysisRef(
            id="test", kind=kind, project_id="test", repo_key="", head_sha=head.sha, config_hash="0" * 64
        ),
        snapshot=SnapshotRef(sha=head.sha, date=head.committer_date, is_head=True, markers=("head",)),
        workdir=workdir,
        mirror=None,
        scratch=root / "scratch",
        inputs=reader,
        tools=tools or NoTools(),
        git=None,
        llm=NullLlmClient(),
        data=OfflineData(),
        links=RepoLinkProvider({"": RepoLocation("github.com", "reposcope-fixtures", fixture_set)}),
        blobs=FilesystemBlobCache(root / "blobs"),
        languages=LanguageRegistry(()),
        rules=rules,
        findings=FindingBuilderFactory(rules, load_non_production_filter(RULES_DIR), kind),
        progress=BroadcastProgress(),
        clock=HeadClock(head.committer_date),
        seed=step_seed(step.id),
        log=structlog.get_logger("test"),
        run=RunInfo(
            coverage_notes=(),
            tool_versions={},
            pipeline_version="2.0.0",
            product_name="RepoMonitor",
        ),
        step_id=step.id,
    )


def _exists(fixture_set: str, key: str) -> bool:
    source = FixtureSource(FIXTURE_ARTIFACTS, fixture_set)
    return bool(source.keys_matching(key)) if "*" in key else source.path_for(key, None) is not None


def utc(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)
