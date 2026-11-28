"""Measures, plan and simulator contract (Abschnitt 11.5, BE-22)."""

from enum import StrEnum
from typing import Literal

from pydantic import Field

from app.domain.models.common import Effort, Model, NonEmptyStr
from app.domain.models.graph import Edge
from app.domain.models.scores import GradeImpact


class MeasureType(StrEnum):
    BREAK_CYCLE = "break_cycle"
    FIX_VIOLATION = "fix_violation"
    ROUTE_VIA_API = "route_via_api"
    SPLIT_CLASS = "split_class"
    REDUCE_COMPLEXITY = "reduce_complexity"
    REMOVE_DUPLICATION = "remove_duplication"
    UPGRADE_DEPENDENCY = "upgrade_dependency"
    REMOVE_SECRET = "remove_secret"  # noqa: S105 - measure type name, not a secret
    SHARE_KNOWLEDGE = "share_knowledge"
    ADD_TESTS = "add_tests"


ActionKind = Literal[
    "cut_edge",
    "invert_edge",
    "reroute_edge",
    "split_class",
    "extract_function",
    "remove_clone",
    "upgrade_dependency",
    "remove_secret",
    "add_owner",
    "add_test",
]


class MeasureAction(Model):
    """A concrete, machine-applicable action (e.g. which edge to cut, which methods form a new class)."""

    kind: ActionKind
    entity_ids: tuple[str, ...] = ()
    edge_ids: tuple[str, ...] = ()
    groups: tuple[tuple[str, ...], ...] = ()
    """E.g. the method groups of an LCOM4 class split."""
    params: dict[str, str | int | float | bool] = Field(default_factory=dict)
    label: str = ""

    @classmethod
    def cut_edge(cls, edge: Edge, label: str = "") -> "MeasureAction":
        return cls(kind="cut_edge", entity_ids=(edge.source, edge.target), edge_ids=(edge.id,), label=label)

    @classmethod
    def split_class(
        cls, class_id: str, groups: tuple[tuple[str, ...], ...], label: str = ""
    ) -> "MeasureAction":
        return cls(kind="split_class", entity_ids=(class_id,), groups=groups, label=label)


class Measure(Model):
    id: NonEmptyStr
    type: MeasureType
    title: NonEmptyStr
    finding_fingerprints: tuple[str, ...]
    actions: tuple[MeasureAction, ...]
    expected_impact: tuple[GradeImpact, ...]
    effort: Effort
    rationale: str
    assumptions: tuple[str, ...] = ()
    literature: tuple[str, ...] = ()
    priority: float = 0.0


class MeasureList(Model):
    measures: tuple[Measure, ...]


class PlanStep(Model):
    rank: int = Field(ge=1)
    measure_id: NonEmptyStr
    cumulative_impact: tuple[GradeImpact, ...]
    """Overall and per-dimension grade after applying measures 1..rank (greedy re-simulation)."""


class MatrixPoint(Model):
    """Point of the impact/effort matrix (FE-09)."""

    measure_id: NonEmptyStr
    impact: float
    effort_points: float = Field(ge=0.0)
    quadrant: Literal["quick_win", "big_project", "fill_in", "thankless"]


class MeasurePlan(Model):
    measures: tuple[Measure, ...]
    steps: tuple[PlanStep, ...]
    grade_path: tuple[str, ...] = ()
    """E.g. ``("C", "C (+4)", "B")``."""
    statement: str = ""
    """E.g. "Mit Maßnahmen 1–5: C → B"."""
    matrix: tuple[MatrixPoint, ...] = ()


class SimMetrics(Model):
    propagation_cost: float = Field(ge=0.0, le=1.0)
    largest_cycle_size: int = Field(ge=0)
    cycle_count: int = Field(ge=0)
    files_in_cycles: int = Field(ge=0)
    modules_in_cycles: int = Field(ge=0)


class SimCandidate(Model):
    """Candidate file edge whose removal resolves cycles; indices refer to ``view.filegraph``."""

    source_index: int = Field(ge=0)
    target_index: int = Field(ge=0)
    weight: float = Field(ge=0.0)
    module_pair: tuple[str, str] | None = None
    edge_id: str | None = None
    rank: int = Field(ge=1)


class SimScenario(Model):
    k: int | Literal["all"]
    metrics: SimMetrics


class SimulatorPayload(Model):
    candidates: tuple[SimCandidate, ...] = Field(max_length=400)
    baseline: SimMetrics
    scenarios: tuple[SimScenario, ...]
    algorithm_version: NonEmptyStr
    """Shared with the TypeScript implementation (FE-09); parity is tested on common vectors."""
