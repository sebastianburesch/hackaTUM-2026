"""Step interface (Abschnitt 12.2)."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

from pydantic import BaseModel, ConfigDict

from app.contracts.stages import BOTH, Scope, Stage
from app.domain.models.common import CoverageNote
from app.domain.models.findings import Finding
from app.domain.models.inventory import RepoProfile
from app.domain.models.metrics import MetricTable
from app.ports.tools import ToolFailed, ToolInvocation, ToolName, ToolOutput

if TYPE_CHECKING:
    from app.pipeline.context import StepContext

__all__ = [
    "Applicability",
    "CliToolStep",
    "NoParams",
    "PipelineStep",
    "StepParams",
    "StepResult",
    "ToolFailed",
]


class StepParams(BaseModel):
    """Base class for step parameters. Defaults live here; ``pipeline.yaml`` only overrides."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class NoParams(StepParams):
    pass


@dataclass(frozen=True)
class Applicability:
    applies: bool
    reason: str = ""

    @classmethod
    def yes(cls) -> "Applicability":
        return cls(True)

    @classmethod
    def no(cls, reason: str) -> "Applicability":
        return cls(False, reason)


@dataclass(frozen=True)
class StepResult:
    artifacts: Mapping[str, BaseModel] = field(default_factory=dict)
    findings: tuple[Finding, ...] = ()
    """Stored as ``findings/<step_id>`` (the step must declare that key in ``provides``)."""
    metrics: MetricTable | None = None
    """Stored as ``metrics/<step_id>``."""
    coverage: CoverageNote | None = None
    message: str = ""
    """Run metadata for ``step_runs.message`` (e.g. cache hit rates). Never part of an artifact."""


class PipelineStep(ABC):
    """A registered pipeline step. The class attributes ARE the step's contract (single source of truth): the
    registry derives the execution plan and the artifact producer of every key from them and validates them
    (``app/pipeline/registry.py``, ``tests/contract/test_contracts.py``)."""

    id: ClassVar[str]
    module_id: ClassVar[str]
    """Owning module (``be-xx``/``backbone``): written into findings and coverage notes and checked against
    the rule owners (``app/contracts/modules.py``)."""
    stage: ClassVar[Stage]
    scope: ClassVar[Scope]
    version: ClassVar[str]
    """Bump on logic changes → invalidates the step cache."""
    requires: ClassVar[tuple[str, ...]] = ()
    optional_requires: ClassVar[tuple[str, ...]] = ()
    snapshot_requires: ClassVar[tuple[str, ...]] = ()
    """Keys read from *other* snapshots (timeline steps, BE-25) via ``ctx.inputs.at(snapshot)``."""
    provides: ClassVar[tuple[str, ...]]
    optional: ClassVar[bool] = False
    """Failure → coverage gap instead of job failure."""
    analysis_kinds: ClassVar[frozenset[str]] = BOTH
    enabled_by_default: ClassVar[bool] = True
    """Whether the step runs when ``pipeline.yaml`` has no ``enabled`` key for it."""
    Params: ClassVar[type[StepParams]] = NoParams
    tools: ClassVar[tuple[ToolName, ...]] = ()
    """Tools the step uses; their versions are part of the cache key."""

    def applies_to(self, profile: RepoProfile | None, params: StepParams) -> Applicability:
        """E.g. only if Java is present. ``profile`` is ``None`` before ``repo.profile`` exists."""
        return Applicability.yes()

    @abstractmethod
    def run(self, ctx: "StepContext", params: StepParams) -> StepResult: ...


class CliToolStep(PipelineStep, ABC):
    """Base for all CLI tools: invocation and normalization are strictly separated."""

    tool: ClassVar[ToolName]
    timeout_s: ClassVar[int] = 900
    ok_exit_codes: ClassVar[frozenset[int]] = frozenset({0})

    @abstractmethod
    def build_invocation(self, ctx: "StepContext", params: StepParams) -> ToolInvocation: ...

    @abstractmethod
    def normalize(self, output: ToolOutput, ctx: "StepContext", params: StepParams) -> StepResult: ...

    def run(self, ctx: "StepContext", params: StepParams) -> StepResult:
        if ctx.tools.version(self.tool) is None:
            raise ToolUnavailableError(self.tool)
        out = ctx.tools.run(self.build_invocation(ctx, params))
        if out.exit_code not in self.ok_exit_codes:
            raise ToolFailed(self.tool, out.exit_code, out.stderr[-4000:])
        return self.normalize(out, ctx, params)


class ToolUnavailableError(RuntimeError):
    """Raised by ``CliToolStep`` when its tool is missing; the runner records ``not_applicable``."""

    def __init__(self, tool: ToolName) -> None:
        super().__init__(f"tool {tool.value!r} not installed")
        self.tool = tool
