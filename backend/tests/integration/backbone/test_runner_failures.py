"""Runner failure semantics (Abschnitt 12.5): optional failures → coverage gap, non-optional → job fails with a
clear error, undeclared inputs are contract violations."""

from pathlib import Path
from typing import ClassVar

from app.contracts.steps import STEP_SPEC_BY_ID
from app.domain.models.graph import CodeGraph
from app.pipeline.context import StepContext
from app.pipeline.registry import StepRegistry, register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.pipeline.stubs import FixtureSource, StubParams
from app.services.analyses import RepoInput
from app.steps import all_steps
from tests.conftest import BackendFactory, drain
from tests.support import FIXTURE_ARTIFACTS

RUFF = STEP_SPEC_BY_ID["analyze.lint.ruff"]
CYCLES = STEP_SPEC_BY_ID["analyze.cycles"]


@register_step
class FailingRuff(PipelineStep):
    id: ClassVar[str] = RUFF.id
    module_id: ClassVar[str] = RUFF.module_id
    stage = RUFF.stage
    scope = RUFF.scope
    version: ClassVar[str] = "test"
    requires: ClassVar[tuple[str, ...]] = RUFF.requires
    provides: ClassVar[tuple[str, ...]] = RUFF.provides
    optional: ClassVar[bool] = True
    Params = StubParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        raise RuntimeError("ruff crashed")


@register_step
class SneakyCycles(PipelineStep):
    id: ClassVar[str] = CYCLES.id
    module_id: ClassVar[str] = CYCLES.module_id
    stage = CYCLES.stage
    scope = CYCLES.scope
    version: ClassVar[str] = "test"
    requires: ClassVar[tuple[str, ...]] = ("model.modules",)
    provides: ClassVar[tuple[str, ...]] = CYCLES.provides

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        ctx.inputs.get("model.graph", CodeGraph)  # not declared → UndeclaredInput
        return StepResult()


def _run(backend_factory: BackendFactory, repo: Path, extra: list[type[PipelineStep]]) -> object:
    backend = backend_factory()
    overrides = {step.id: step for step in extra}
    steps = [step for step in all_steps() if step.id not in overrides]
    backend.registry = StepRegistry(
        [*steps, *overrides.values()],
        stub_source=FixtureSource(FIXTURE_ARTIFACTS, "layered-java"),
        system_stub_source=FixtureSource(FIXTURE_ARTIFACTS, "fullstack-system"),
    )
    project, _ = backend.service.create_project(
        "x", [RepoInput(url="https://github.com/reposcope-fixtures/layered-java", key="layered-java")]
    )
    result = backend.service.request_analyses(project.id, local_paths={"layered-java": str(repo)})
    drain(backend)
    return backend.metadata.analyses.get(result.analysis_ids[0])


def test_optional_failure_becomes_coverage_gap(
    backend_factory: BackendFactory, fixture_repos: dict[str, Path]
) -> None:
    analysis = _run(backend_factory, fixture_repos["layered-java"], [FailingRuff])
    assert analysis.status == "succeeded"  # type: ignore[attr-defined]
    notes = {n["step_id"]: n for n in analysis.coverage["notes"]}  # type: ignore[attr-defined]
    assert notes["analyze.lint.ruff"]["status"] == "failed"
    assert "ruff crashed" in notes["analyze.lint.ruff"]["reason"]


def test_contract_violation_fails_the_job(
    backend_factory: BackendFactory, fixture_repos: dict[str, Path]
) -> None:
    analysis = _run(backend_factory, fixture_repos["layered-java"], [SneakyCycles])
    assert analysis.status == "failed"  # type: ignore[attr-defined]
    assert analysis.error["step"] == "analyze.cycles"  # type: ignore[attr-defined]
    assert "UndeclaredInput" in analysis.error["message"]  # type: ignore[attr-defined]
