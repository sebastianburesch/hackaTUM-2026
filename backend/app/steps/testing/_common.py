"""Shared helpers of BE-17 (test path patterns, metric tables). Pure and deterministic."""

from collections.abc import Iterable
from functools import cache
from pathlib import Path
from typing import Literal

import yaml

from app.domain.canonical import round_half_up
from app.domain.models.common import CodeSpan, CoverageNote, SourceRef
from app.domain.models.facts import Fact
from app.domain.models.metrics import MetricRow, MetricTable
from app.pipeline.rules import PathPatterns
from app.pipeline.step import PipelineStep

REPO = "repo:"
FILTERS = Path(__file__).resolve().parents[3] / "rules" / "filters"


@cache
def test_patterns() -> PathPatterns:
    """``rules/filters/tests.yaml`` (owned by BE-17)."""
    raw = yaml.safe_load((FILTERS / "tests.yaml").read_text(encoding="utf-8")) or {}
    return PathPatterns("tests", tuple(raw.get("patterns", ())))


def r6(value: float) -> float:
    return round_half_up(value, 6)


def ratio(numerator: float, denominator: float) -> float | None:
    """``None`` if the denominator is 0 (2.5: null is not 0)."""
    return r6(numerator / denominator) if denominator else None


def metric_table(step_id: str, rows: Iterable[tuple[str, str, float | None]]) -> MetricTable:
    unique = {(m, e): v for m, e, v in rows}
    return MetricTable(
        step_id=step_id,
        rows=tuple(
            MetricRow(metric_id=m, entity_id=e, value=None if v is None else r6(v))
            for (m, e), v in sorted(unique.items())
        ),
    )


def fact(
    step: PipelineStep,
    metric_id: str,
    entity_id: str,
    value: float | int,
    label: str,
    *,
    unit: str | None = None,
    spans: tuple[CodeSpan, ...] = (),
) -> Fact:
    source = SourceRef(step_id=step.id, step_version=step.version, module_id=step.module_id)
    return Fact.make(metric_id, entity_id, value, label, source, unit=unit, spans=spans)


def note(
    step: PipelineStep, status: Literal["reduced", "failed", "not_applicable", "skipped"], reason: str
) -> CoverageNote:
    return CoverageNote(step_id=step.id, module_id=step.module_id, status=status, reason=reason)


def pct(value: float) -> str:
    return f"{round_half_up(value * 100, 0):.0f} %"
