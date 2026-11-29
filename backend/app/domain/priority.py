"""THE priority function used in stages 5, 6 (selection) and 7 (ranking) (Abschnitt 26, BE-22).

Owner after B5: BE-22 (this file replaces the backbone placeholder). The backbone version implements the
documented formula with project-heuristic weights so that ranking is deterministic from day one.
The LLM never influences priority (Abschnitt 2.4).
"""

from dataclasses import dataclass

from app.domain.models.common import Effort, Severity

SEVERITY_WEIGHT: dict[Severity, float] = {
    Severity.INFO: 0.25,
    Severity.LOW: 0.5,
    Severity.MEDIUM: 1.0,
    Severity.HIGH: 2.0,
    Severity.CRITICAL: 4.0,
}
"""Project heuristic (``heuristic:ADR-0010``); BE-22 moves it to ``rules/grading/effort.yaml``."""

EFFORT_COST: dict[Effort, float] = {Effort.S: 1.0, Effort.M: 2.0, Effort.L: 4.0}
DEFAULT_EFFORT_COST = EFFORT_COST[Effort.M]


@dataclass(frozen=True)
class PriorityInput:
    severity: Severity
    delta_overall_score_norm: float
    """Expected Δoverall score of fixing the finding, normalized to [0, 1] (simulation)."""
    reach_percentile: float | None
    """Percentile of the blast radius (D4), fallback fan-in; ``None`` = unknown."""
    churn_percentile: float | None
    """Percentile of 12-month churn; ``None`` = unknown."""
    confidence: float
    production_weight: float
    effort: Effort | None


def _clamp(value: float) -> float:
    return min(1.0, max(0.0, value))


def finding_priority(item: PriorityInput) -> float:
    """``severity_weight × impact_term × change_pressure × confidence × production_weight / effort_cost`` with
    ``impact_term = max(Δoverall_norm, 0.5 + 0.5·pct(reach))`` and ``change_pressure = 0.5 + 0.5·pct(churn)``
    [POC: ``ranking.py``]. Unknown percentiles count as 0 (neutral lower bound, never inflate)."""
    reach = _clamp(item.reach_percentile) if item.reach_percentile is not None else 0.0
    churn = _clamp(item.churn_percentile) if item.churn_percentile is not None else 0.0
    impact_term = max(_clamp(item.delta_overall_score_norm), 0.5 + 0.5 * reach)
    change_pressure = 0.5 + 0.5 * churn
    effort_cost = EFFORT_COST[item.effort] if item.effort is not None else DEFAULT_EFFORT_COST
    return (
        SEVERITY_WEIGHT[item.severity]
        * impact_term
        * change_pressure
        * _clamp(item.confidence)
        * _clamp(item.production_weight)
        / effort_cost
    )


def measure_priority(
    delta_overall_score: float, severity: Severity, confidence: float, effort: Effort
) -> float:
    """``Δoverall_score × severity_weight × confidence / effort_cost``."""
    return (
        max(0.0, delta_overall_score) * SEVERITY_WEIGHT[severity] * _clamp(confidence) / EFFORT_COST[effort]
    )
