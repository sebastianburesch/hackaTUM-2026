"""Step registry and execution plan (Abschnitt 12.3, 12.5).

No auto-discovery: ``app/steps/__init__.py`` lists the module packages, each exports ``STEPS``. Every step
class must be decorated with ``@register_step`` and match its declaration in ``app/contracts/steps.py``.
Validation errors are start errors of the worker (fail fast) and are unit-tested
(``tests/contract/test_registry.py``).
"""

import fnmatch
import heapq
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal, TypeVar

from app.contracts.modules import MODULE_BY_PACKAGE
from app.contracts.stages import Scope, Stage
from app.contracts.steps import STEP_SPEC_BY_ID, STEP_SPECS, StepSpec
from app.pipeline.step import PipelineStep
from app.pipeline.stubs import FixtureSource, make_stub_step

S = TypeVar("S", bound=type[PipelineStep])

Phase = Literal["A", "B", "C"]


class RegistryError(ValueError):
    pass


def register_step(cls: S) -> S:
    """Mark a step class as registered after checking its class attributes against the manifest."""
    errors = _declaration_errors(cls)
    if errors:
        raise RegistryError(f"{cls.__qualname__}: " + "; ".join(errors))
    cls.__registered__ = True  # type: ignore[attr-defined]
    return cls


def _declaration_errors(cls: type[PipelineStep]) -> list[str]:
    errors: list[str] = []
    for attr in ("id", "module_id", "stage", "scope", "version", "provides"):
        if not hasattr(cls, attr):
            errors.append(f"missing class attribute {attr!r}")
    if errors:
        return errors
    spec = STEP_SPEC_BY_ID.get(cls.id)
    if spec is None:
        return [f"step id {cls.id!r} is not declared in app/contracts/steps.py (new steps need a CCR)"]
    if cls.module_id != spec.module_id:
        errors.append(f"module_id {cls.module_id!r} != declared {spec.module_id!r}")
    if Stage(cls.stage) != spec.stage:
        errors.append(f"stage {cls.stage} != declared {spec.stage}")
    if Scope(cls.scope) != spec.scope:
        errors.append(f"scope {cls.scope} != declared {spec.scope}")
    if tuple(cls.provides) != spec.provides:
        errors.append(f"provides {cls.provides} != declared {spec.provides}")
    if frozenset(cls.analysis_kinds) != spec.analysis_kinds:
        errors.append(
            f"analysis_kinds {sorted(cls.analysis_kinds)} != declared {sorted(spec.analysis_kinds)}"
        )
    package = ".".join(cls.__module__.split(".")[:3])
    owner = MODULE_BY_PACKAGE.get(package)
    if owner is not None and owner != cls.module_id and not getattr(cls, "is_stub", False):
        errors.append(f"defined in package {package} (owned by {owner}) but declares module {cls.module_id}")
    return errors


@dataclass(frozen=True)
class PlannedStep:
    step: PipelineStep
    spec: StepSpec
    phase: Phase
    is_stub: bool

    @property
    def id(self) -> str:
        return self.spec.id


@dataclass(frozen=True)
class ExecutionPlan:
    kind: Literal["repo", "system"]
    steps: tuple[PlannedStep, ...]
    missing: tuple[str, ...]
    """Declared steps without real implementation and without stub (their outputs are unavailable)."""

    def phase(self, phase: Phase) -> tuple[PlannedStep, ...]:
        return tuple(s for s in self.steps if s.phase == phase)

    @property
    def stubbed_keys(self) -> tuple[str, ...]:
        return tuple(sorted({k for s in self.steps if s.is_stub for k in s.spec.provides}))


def _provides_match(provided: str, wanted: str) -> bool:
    """Does a provided key (possibly a pattern) satisfy a wanted key or glob?"""
    if provided == wanted:
        return True
    if "*" in wanted:
        return fnmatch.fnmatchcase(provided, wanted) or (
            "*" in provided and fnmatch.fnmatchcase(wanted.replace("*", "x"), provided)
        )
    return "*" in provided and fnmatch.fnmatchcase(wanted, provided)


class StepRegistry:
    """Validated set of real steps (+ stubs) from which execution plans are built."""

    def __init__(
        self,
        steps: Iterable[type[PipelineStep]],
        *,
        stub_source: FixtureSource | None = None,
        system_stub_source: FixtureSource | None = None,
        forced_stub_keys: Iterable[str] = (),
    ) -> None:
        self._real: dict[str, type[PipelineStep]] = {}
        for cls in steps:
            if not getattr(cls, "__registered__", False):
                raise RegistryError(
                    f"{cls.__qualname__} is listed in STEPS but not decorated with @register_step"
                )
            errors = _declaration_errors(cls)
            if errors:
                raise RegistryError(f"{cls.__qualname__}: " + "; ".join(errors))
            if cls.id in self._real:
                raise RegistryError(f"duplicate step id {cls.id!r}")
            self._real[cls.id] = cls
        self._stub_source = stub_source
        self._system_stub_source = system_stub_source
        forced = set(forced_stub_keys)
        self._forced_stub_steps = {spec.id for spec in STEP_SPECS if forced & set(spec.provides)}
        unknown_forced = forced - {k for spec in STEP_SPECS for k in spec.provides}
        if unknown_forced:
            raise RegistryError(f"pipeline.yaml stubs reference unknown keys: {sorted(unknown_forced)}")

    @property
    def real_step_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._real))

    def plan(self, kind: Literal["repo", "system"], enabled: dict[str, bool] | None = None) -> ExecutionPlan:
        source = self._system_stub_source if kind == "system" else self._stub_source
        chosen: list[tuple[StepSpec, type[PipelineStep], bool]] = []
        missing: list[str] = []
        for spec in STEP_SPECS:
            if kind not in spec.analysis_kinds:
                continue
            if enabled is not None and not enabled.get(spec.id, spec.enabled_by_default):
                continue
            real = self._real.get(spec.id)
            use_stub = real is None or spec.id in self._forced_stub_steps
            if use_stub:
                if source is None:
                    missing.append(spec.id)
                    continue
                chosen.append((spec, make_stub_step(spec, source), True))
            else:
                assert real is not None
                chosen.append((spec, real, False))

        ordered, deps = self._order(chosen, kind)
        phases = self._phases(ordered, deps, kind)
        planned = tuple(
            PlannedStep(step=cls(), spec=spec, phase=phases[spec.id], is_stub=is_stub)
            for spec, cls, is_stub in ordered
        )
        return ExecutionPlan(kind=kind, steps=planned, missing=tuple(sorted(missing)))

    @staticmethod
    def _inputs(cls: type[PipelineStep]) -> tuple[tuple[str, bool], ...]:
        return tuple((k, True) for k in cls.requires) + tuple((k, False) for k in cls.optional_requires)

    def _order(
        self, chosen: Sequence[tuple[StepSpec, type[PipelineStep], bool]], kind: str
    ) -> tuple[list[tuple[StepSpec, type[PipelineStep], bool]], dict[str, set[str]]]:
        by_id = {spec.id: (spec, cls, stub) for spec, cls, stub in chosen}
        producers: dict[str, list[str]] = {}
        for spec, _cls, _stub in chosen:
            for key in spec.provides:
                producers.setdefault(key, []).append(spec.id)

        deps: dict[str, set[str]] = {step_id: set() for step_id in by_id}
        for spec, cls, _stub in chosen:
            for wanted, required in self._inputs(cls):
                sources = sorted(
                    {pid for key, pids in producers.items() if _provides_match(key, wanted) for pid in pids}
                )
                sources = [s for s in sources if s != spec.id]
                if required and not sources and "*" not in wanted:
                    raise RegistryError(
                        f"{spec.id} requires {wanted!r} but no step produces it in {kind} analyses"
                    )
                for source_id in sources:
                    source_spec = by_id[source_id][0]
                    if source_spec.stage > spec.stage:
                        raise RegistryError(
                            f"{spec.id} (stage {int(spec.stage)}) reads {wanted!r} from {source_id} "
                            f"(stage {int(source_spec.stage)}): inputs must come from earlier stages or earlier in the same stage"
                        )
                    deps[spec.id].add(source_id)

        # Kahn's algorithm; ties broken by (stage, step id).
        indegree = {sid: len(d) for sid, d in deps.items()}
        dependents: dict[str, set[str]] = {sid: set() for sid in deps}
        for sid, ds in deps.items():
            for d in ds:
                dependents[d].add(sid)
        heap = [(int(by_id[sid][0].stage), sid) for sid, n in indegree.items() if n == 0]
        heapq.heapify(heap)
        order: list[str] = []
        while heap:
            _stage, sid = heapq.heappop(heap)
            order.append(sid)
            for nxt in sorted(dependents[sid]):
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    heapq.heappush(heap, (int(by_id[nxt][0].stage), nxt))
        if len(order) != len(by_id):
            cyclic = sorted(sid for sid, n in indegree.items() if n > 0)
            raise RegistryError(f"dependency cycle between steps: {cyclic}")
        stages = [int(by_id[sid][0].stage) for sid in order]
        if stages != sorted(stages):
            raise RegistryError("internal error: plan is not ordered by stage")
        return [by_id[sid] for sid in order], deps

    @staticmethod
    def _phases(
        ordered: Sequence[tuple[StepSpec, type[PipelineStep], bool]], deps_of: dict[str, set[str]], kind: str
    ) -> dict[str, Phase]:
        """A = history steps of stages 1–3 that need no snapshot artifact; B = snapshot steps of stages 1–5
        (run for every timeline snapshot and again for HEAD); C = everything else (HEAD only)."""
        phases: dict[str, Phase] = {}
        if kind == "system":
            return {spec.id: "C" for spec, _cls, _stub in ordered}
        for spec, _cls, _stub in ordered:
            deps = deps_of[spec.id]
            if (
                spec.scope is Scope.HISTORY
                and spec.stage <= Stage.MODEL
                and all(phases.get(d) == "A" for d in deps)
            ):
                phases[spec.id] = "A"
            elif spec.scope is Scope.SNAPSHOT and spec.stage <= Stage.ANALYZE:
                phases[spec.id] = "B"
            else:
                phases[spec.id] = "C"
        return phases
