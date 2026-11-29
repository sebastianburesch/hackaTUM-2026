"""Step registry and execution plan (Abschnitt 12.3, 12.5).

No auto-discovery: ``app/steps/__init__.py`` lists the module packages, each exports ``STEPS``. Every step
class must be decorated with ``@register_step``. The step classes are the single source of truth: the
registry validates their declarations, derives the producer of every artifact key and builds the plan.
Validation errors are start errors of the worker (fail fast) and are unit-tested
(``tests/contract/test_contracts.py``).
"""

import fnmatch
import heapq
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, TypeVar

from app.contracts.artifacts import ARTIFACT_TYPES, PER_STEP_PATTERNS, SYSTEM_MERGED_KEYS, spec_for
from app.contracts.stages import BOTH, Scope, Stage
from app.pipeline.step import PipelineStep

S = TypeVar("S", bound=type[PipelineStep])

Phase = Literal["A", "B", "C"]
Kind = Literal["repo", "system"]


class RegistryError(ValueError):
    pass


def register_step(cls: S) -> S:
    """Mark a step class as registered after checking its class attributes."""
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
    try:
        Stage(cls.stage)
        Scope(cls.scope)
    except ValueError as exc:
        errors.append(str(exc))
    kinds = frozenset(cls.analysis_kinds)
    if not kinds or not kinds <= BOTH:
        errors.append(f"analysis_kinds {sorted(kinds)} must be a non-empty subset of {sorted(BOTH)}")
    for key in cls.provides:
        if key.startswith(("findings/", "metrics/")):
            if key.split("/", 1)[1] != cls.id:
                errors.append(f"{key!r} may only be provided by step {key.split('/', 1)[1]!r}")
        elif key not in ARTIFACT_TYPES:
            errors.append(f"provides {key!r} which is not in ARTIFACT_TYPES (app/contracts/artifacts.py)")
    return errors


def _producers(steps: Iterable[type[PipelineStep]], kind: str) -> dict[str, str]:
    """Catalog key → producing step ID for one analysis kind (per-step keys are implied by the step ID)."""
    producers: dict[str, str] = {}
    for cls in steps:
        if kind not in cls.analysis_kinds:
            continue
        for key in cls.provides:
            if key.startswith(("findings/", "metrics/")):
                continue
            if key in producers:
                raise RegistryError(
                    f"artifact {key!r} has more than one producer in {kind} analyses: {producers[key]}, {cls.id}"
                )
            producers[key] = cls.id
    return producers


@dataclass(frozen=True)
class PlannedStep:
    step: PipelineStep
    phase: Phase

    @property
    def id(self) -> str:
        return self.step.id

    @property
    def spec(self) -> type[PipelineStep]:
        """The step class (its class attributes are the step's declaration)."""
        return type(self.step)


@dataclass(frozen=True)
class ExecutionPlan:
    kind: Kind
    steps: tuple[PlannedStep, ...]
    producers: Mapping[str, str] = field(default_factory=dict)
    """Catalog key → producing step ID in this analysis kind (all registered steps, not only planned ones)."""

    def phase(self, phase: Phase) -> tuple[PlannedStep, ...]:
        return tuple(s for s in self.steps if s.phase == phase)

    def producer_of(self, key: str) -> str:
        return producer_of(self.producers, key)


def producer_of(producers: Mapping[str, str], key: str) -> str:
    """Step ID that must produce ``key`` (``findings/<id>``/``metrics/<id>`` → ``<id>``)."""
    spec = spec_for(key)
    if spec.key in PER_STEP_PATTERNS:
        return key.split("/", 1)[1]
    producer = producers.get(spec.key)
    if producer is None:
        raise KeyError(f"{key!r} has no producer in this analysis kind")
    return producer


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
    """Validated set of real steps from which execution plans are built."""

    def __init__(self, steps: Iterable[type[PipelineStep]]) -> None:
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
        self._producers: dict[str, dict[str, str]] = {
            kind: _producers(self._real.values(), kind) for kind in ("repo", "system")
        }
        for key in ARTIFACT_TYPES:
            if key not in PER_STEP_PATTERNS and not any(key in p for p in self._producers.values()):
                raise RegistryError(f"artifact {key!r} has no producer step")
        for key in SYSTEM_MERGED_KEYS:
            if self._producers["system"].get(key) != "system.merge":
                raise RegistryError(f"{key!r} must be produced by system.merge in system analyses")

    @property
    def real_step_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._real))

    @property
    def steps(self) -> tuple[type[PipelineStep], ...]:
        return tuple(self._real[sid] for sid in sorted(self._real))

    def producer_of(self, key: str, kind: str) -> str:
        """Step ID that must produce ``key`` in analyses of ``kind``."""
        return producer_of(self._producers[kind], key)

    def plan(self, kind: Kind, enabled: Mapping[str, bool] | None = None) -> ExecutionPlan:
        chosen = [
            cls
            for cls in self._real.values()
            if kind in cls.analysis_kinds and (enabled is None or enabled.get(cls.id, cls.enabled_by_default))
        ]
        ordered, deps = self._order(chosen, kind)
        phases = self._phases(ordered, deps, kind)
        planned = tuple(PlannedStep(step=cls(), phase=phases[cls.id]) for cls in ordered)
        return ExecutionPlan(kind=kind, steps=planned, producers=dict(self._producers[kind]))

    @staticmethod
    def _inputs(cls: type[PipelineStep]) -> tuple[tuple[str, bool], ...]:
        return tuple((k, True) for k in cls.requires) + tuple((k, False) for k in cls.optional_requires)

    def _order(
        self, chosen: Sequence[type[PipelineStep]], kind: str
    ) -> tuple[list[type[PipelineStep]], dict[str, set[str]]]:
        by_id = {cls.id: cls for cls in chosen}
        producers: dict[str, list[str]] = {}
        for cls in chosen:
            for key in cls.provides:
                producers.setdefault(key, []).append(cls.id)

        deps: dict[str, set[str]] = {step_id: set() for step_id in by_id}
        for spec in chosen:
            for wanted, required in self._inputs(spec):
                sources = sorted(
                    {pid for key, pids in producers.items() if _provides_match(key, wanted) for pid in pids}
                )
                sources = [s for s in sources if s != spec.id]
                if required and not sources and "*" not in wanted:
                    raise RegistryError(
                        f"{spec.id} requires {wanted!r} but no step produces it in {kind} analyses"
                    )
                for source_id in sources:
                    source_spec = by_id[source_id]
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
        heap = [(int(by_id[sid].stage), sid) for sid, n in indegree.items() if n == 0]
        heapq.heapify(heap)
        order: list[str] = []
        while heap:
            _stage, sid = heapq.heappop(heap)
            order.append(sid)
            for nxt in sorted(dependents[sid]):
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    heapq.heappush(heap, (int(by_id[nxt].stage), nxt))
        if len(order) != len(by_id):
            cyclic = sorted(sid for sid, n in indegree.items() if n > 0)
            raise RegistryError(f"dependency cycle between steps: {cyclic}")
        stages = [int(by_id[sid].stage) for sid in order]
        if stages != sorted(stages):
            raise RegistryError("internal error: plan is not ordered by stage")
        return [by_id[sid] for sid in order], deps

    @staticmethod
    def _phases(
        ordered: Sequence[type[PipelineStep]], deps_of: dict[str, set[str]], kind: str
    ) -> dict[str, Phase]:
        """A = history steps of stages 1–3 that need no snapshot artifact; B = snapshot steps of stages 1–5
        (run for every timeline snapshot and again for HEAD); C = everything else (HEAD only)."""
        phases: dict[str, Phase] = {}
        if kind == "system":
            return {spec.id: "C" for spec in ordered}
        for spec in ordered:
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
