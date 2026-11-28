"""Shared helpers of BE-25: series naming, metric directions, cutoff handling.

Series IDs:
- catalog metrics keep their ID (``metric_id`` of a ``MetricTable`` row); count-like metrics are additionally
  normalized to the code size as ``<metric_id>:per_kloc`` [POC], drift is computed on the normalized series;
- ``score:overall`` and ``score:<dimension>`` (BE-21 scores of each snapshot, the same grading function);
- ``structure.<field>`` (``structure.summary``), ``process.<field>`` (``evolution.process``, month of the snapshot);
- ``findings:per_kloc`` (findings of snapshot-scope steps per 1000 code lines), ``loc_code``;
- ``cycle_size`` with entity ``cycle:<members>`` (cycle matched over the snapshots by member overlap).
"""

from datetime import UTC, date, datetime

from app.domain.canonical import round_half_up
from app.domain.models.common import Direction
from app.domain.models.rules import RuleCatalog

DEFAULT_CUTOFF = "2025-03-01"
PER_KLOC = "per_kloc"

COUNT_UNITS = frozenset(
    {
        "files",
        "pairs",
        "imports",
        "dependencies",
        "cycles",
        "concerns",
        "components",
        "paths",
        "findings",
        "count",
    }
)
"""Units of metrics that grow with the code base: normalized per 1000 code lines."""

H, L, N = Direction.HIGHER_IS_BETTER, Direction.LOWER_IS_BETTER, Direction.NEUTRAL

STRUCTURE_FIELDS: dict[str, tuple[Direction, bool]] = {
    # field → (direction, normalize per KLOC)
    "propagation_cost_file": (L, False),
    "propagation_cost_module": (L, False),
    "propagation_cost_file_product": (L, False),
    "module_cycle_count": (L, False),
    "largest_module_cycle": (L, False),
    "file_cycle_count": (L, True),
    "largest_file_cycle": (L, False),
    "code_share_in_module_cycles": (L, False),
    "modularity_q": (H, False),
    "ami": (H, False),
    "cross_module_edge_share": (L, False),
    "conformance": (H, False),
    "violation_count": (L, True),
}

PROCESS_FIELDS: dict[str, Direction] = {
    "change_amplification_median": L,
    "change_amplification_p90": L,
    "change_entropy": N,
    "rework_rate": L,
    "cross_module_commit_share": L,
    "median_lines_per_commit": N,
    "median_files_per_commit": N,
    "large_commit_share": L,
    "production_without_tests_share": L,
    "bugfix_share": L,
    "conventional_commit_share": H,
    "test_coevolution": H,
}


def r6(value: float) -> float:
    return round_half_up(value, 6)


def base_metric(series_id: str) -> str:
    return series_id.removesuffix(f":{PER_KLOC}")


def direction_of(series_id: str, rules: RuleCatalog) -> Direction:
    """Direction of a series: catalog ``direction`` for metrics, fixed tables for scores/structure/process."""
    metric = base_metric(series_id)
    if metric.startswith("score:"):
        return H
    if metric == "findings":
        return L
    if metric.startswith("structure."):
        entry = STRUCTURE_FIELDS.get(metric.removeprefix("structure."))
        return entry[0] if entry else N
    if metric.startswith("process."):
        return PROCESS_FIELDS.get(metric.removeprefix("process."), N)
    definition = rules.metrics.get(metric)
    return definition.direction if definition is not None else N


def cutoff_datetime(value: str | None) -> datetime:
    day = date.fromisoformat(value or DEFAULT_CUTOFF)
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def cutoff_label(value: str | None) -> str:
    day = date.fromisoformat(value or DEFAULT_CUTOFF)
    return f"{day.day:02d}.{day.month:02d}.{day.year:04d}"
