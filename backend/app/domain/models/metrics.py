"""Metric tables and metric definitions (Abschnitt 11.5, 13.6)."""

from typing import Literal, Self

from pydantic import Field, model_validator

from app.domain.models.common import Direction, Model, NonEmptyStr

MetricLevel = Literal["function", "class", "file", "dir", "module", "subsystem", "repo", "system"]


class MetricRow(Model):
    metric_id: NonEmptyStr
    entity_id: NonEmptyStr
    value: float | None
    """``None`` = not determinable (shown as "–" with reason, never as 0)."""


class MetricTable(Model):
    """Artifact ``metrics/<step_id>``; rows sorted by (metric_id, entity_id)."""

    step_id: NonEmptyStr
    rows: tuple[MetricRow, ...]

    @model_validator(mode="after")
    def _sorted(self) -> Self:
        keys = [(r.metric_id, r.entity_id) for r in self.rows]
        if keys != sorted(keys):
            raise ValueError("MetricTable rows must be sorted by (metric_id, entity_id)")
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate (metric_id, entity_id) rows")
        return self

    def values(self, metric_id: str) -> dict[str, float | None]:
        return {r.entity_id: r.value for r in self.rows if r.metric_id == metric_id}

    def repo_value(self, metric_id: str, repo_entity: str = "repo:") -> float | None:
        return self.values(metric_id).get(repo_entity)


class MetricDef(Model):
    """Entry of ``rules/metrics/<modul>.yaml``."""

    id: NonEmptyStr
    module: NonEmptyStr
    name: NonEmptyStr
    one_liner: NonEmptyStr
    """Explanation card [POC]."""
    definition: NonEmptyStr
    formula: str | None = None
    """LaTeX, rendered with KaTeX."""
    unit: str | None = None
    direction: Direction
    levels: tuple[MetricLevel, ...]
    literature: tuple[str, ...] = ()
    tool: str | None = None
    fact_template: str | None = None
    why_important: str | None = None
    status: Literal["draft", "stable"] = "stable"
    """``draft`` = pre-created by the backbone, the owning module refines it."""
    source: str | None = Field(default=None)
    """Literature ID or ``heuristic:<adr>`` for project-specific metrics (D1–D5)."""
