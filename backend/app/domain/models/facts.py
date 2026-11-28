"""Facts: the verified numbers every finding and every LLM statement is built on (Abschnitt 11.2)."""

from typing import Self

from pydantic import Field, model_validator

from app.domain.ids import fact_id
from app.domain.models.common import CodeSpan, Model, NonEmptyStr, SourceRef


class FactContext(Model):
    """Context that turns a raw number into a statement ("Top 1 % im Repo")."""

    percentile_repo: float | None = Field(default=None, ge=0.0, le=1.0)
    percentile_benchmark: float | None = Field(default=None, ge=0.0, le=1.0)
    threshold: float | None = None
    threshold_source: str | None = None
    rank: int | None = Field(default=None, ge=1)
    total: int | None = Field(default=None, ge=0)
    median: float | None = None


class Fact(Model):
    id: NonEmptyStr
    """Deterministic: ``sha256(metric_id|entity_id)[:12]``; use :meth:`Fact.make`."""
    metric_id: NonEmptyStr
    entity_id: NonEmptyStr
    value: float | int | str | bool
    unit: str | None = None
    label: NonEmptyStr
    """Plain-language text from the metric template, e.g. "17 eingehende Abhängigkeiten (Top 1 %)"."""
    context: FactContext | None = None
    source: SourceRef
    spans: tuple[CodeSpan, ...] = ()

    @model_validator(mode="after")
    def _id(self) -> Self:
        if self.id != fact_id(self.metric_id, self.entity_id):
            raise ValueError("fact id must be sha256(metric_id|entity_id)[:12]")
        return self

    @classmethod
    def make(
        cls,
        metric_id: str,
        entity_id: str,
        value: float | int | str | bool,
        label: str,
        source: SourceRef,
        unit: str | None = None,
        context: FactContext | None = None,
        spans: tuple[CodeSpan, ...] = (),
    ) -> "Fact":
        return cls(
            id=fact_id(metric_id, entity_id),
            metric_id=metric_id,
            entity_id=entity_id,
            value=value,
            unit=unit,
            label=label,
            context=context,
            source=source,
            spans=spans,
        )
