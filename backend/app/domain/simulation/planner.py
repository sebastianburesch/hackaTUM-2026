"""Impact and priority (BE-22, Abschnitt 26).

- ``evaluate``: standalone simulation per measure → ``expected_impact`` and measure priority
  (``Δoverall × severity_weight × confidence / effort_cost``, ``domain.priority.measure_priority``).
- ``rank_findings``: ``impact``, ``effort`` and ``priority`` (``domain.priority.finding_priority``) at every finding.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from app.domain.models.common import Severity
from app.domain.models.findings import Finding
from app.domain.models.measures import Measure
from app.domain.models.scores import GradeImpact
from app.domain.priority import PriorityInput, finding_priority, measure_priority
from app.domain.simulation import SimState, Simulator, impacts
from app.domain.simulation.measures import EffortConfig, EffortInput, Proposal, effort_points


def overall_delta(impact: Sequence[GradeImpact]) -> float:
    return next((i.delta_score for i in impact if i.dimension == "overall"), 0.0)


@dataclass(frozen=True)
class FindingSignals:
    severity: Severity
    confidence: float


def _signals(measure: Measure, by_fp: Mapping[str, Finding]) -> FindingSignals:
    found = [by_fp[fp] for fp in measure.finding_fingerprints if fp in by_fp]
    if not found:
        return FindingSignals(Severity.MEDIUM, 1.0)
    return FindingSignals(
        max((f.severity for f in found), key=lambda s: s.rank), min(f.confidence for f in found)
    )


def _priority(measure: Measure, delta: float, signals: FindingSignals) -> float:
    return round(measure_priority(delta, signals.severity, signals.confidence, measure.effort), 6)


def evaluate(sim: Simulator, proposals: Sequence[Proposal], findings: Sequence[Finding]) -> list[Measure]:
    """Measures with standalone ``expected_impact`` and priority, sorted by (−priority, id)."""
    by_fp = {f.fingerprint: f for f in findings}
    base = sim.baseline
    result: list[Measure] = []
    for prop in proposals:
        impact = impacts(base, sim.score(sim.apply(SimState(), (prop.measure,))))
        measure = prop.measure.model_copy(update={"expected_impact": impact})
        result.append(
            measure.model_copy(
                update={"priority": _priority(measure, overall_delta(impact), _signals(measure, by_fp))}
            )
        )
    return sorted(result, key=lambda m: (-m.priority, m.id))


def rank_findings(
    findings: Sequence[Finding],
    measures: Sequence[Measure],
    size_of: Callable[[Finding], EffortInput],
    cfg: EffortConfig,
    reach: Callable[[Finding], float | None],
    churn: Callable[[Finding], float | None],
) -> list[Finding]:
    """Every finding gets the impact of its best measure (none → no impact), an effort (its measure's or the
    generic heuristic) and the priority of the one priority function; sorted by (−priority, fingerprint)."""
    best: dict[str, Measure] = {}
    for m in measures:
        for fp in m.finding_fingerprints:
            cur = best.get(fp)
            # measures arrive sorted by (−priority, id): on equal impact the first one wins
            if cur is None or overall_delta(m.expected_impact) > overall_delta(cur.expected_impact):
                best[fp] = m
    max_delta = max((max(0.0, overall_delta(m.expected_impact)) for m in best.values()), default=0.0)
    result: list[Finding] = []
    for f in findings:
        measure = best.get(f.fingerprint)
        impact = measure.expected_impact if measure else ()
        effort = measure.effort if measure else cfg.effort(effort_points(cfg, None, size_of(f)))
        delta = overall_delta(impact)
        prio = finding_priority(
            PriorityInput(
                severity=f.severity,
                delta_overall_score_norm=(max(0.0, delta) / max_delta) if max_delta > 0 else 0.0,
                reach_percentile=reach(f),
                churn_percentile=churn(f),
                confidence=f.confidence,
                production_weight=f.production_weight,
                effort=effort,
            )
        )
        result.append(f.model_copy(update={"impact": impact, "effort": effort, "priority": round(prio, 6)}))
    return sorted(result, key=lambda f: (-f.priority, f.fingerprint))
