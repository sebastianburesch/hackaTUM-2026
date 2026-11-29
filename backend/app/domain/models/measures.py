"""Measures of the impact model (Abschnitt 11.5, BE-22): a finding's expected effect is the simulated effect
of its best measure. Measures are internal – they are not shown as a plan."""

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


class SimMetrics(Model):
    propagation_cost: float = Field(ge=0.0, le=1.0)
    largest_cycle_size: int = Field(ge=0)
    cycle_count: int = Field(ge=0)
    files_in_cycles: int = Field(ge=0)
    modules_in_cycles: int = Field(ge=0)
