"""Impact, priority and the greedy measure plan (BE-22, Abschnitt 26).

- ``evaluate``: standalone simulation per measure → ``expected_impact`` and measure priority
  (``Δoverall × severity_weight × confidence / effort_cost``, ``domain.priority.measure_priority``).
- ``rank_findings``: ``impact``, ``effort`` and ``priority`` (``domain.priority.finding_priority``) at every finding.
- ``plan``: greedy with re-simulation – choose the best measure, transform the model, re-evaluate the rest; up to
  ``max_steps`` measures or until the next overall grade is reached. Plus grade path and impact/effort matrix.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from app.domain.canonical import round_half_up
from app.domain.models.common import Grade, Severity
from app.domain.models.findings import Finding
from app.domain.models.measures import MatrixPoint, Measure, MeasurePlan, PlanStep
from app.domain.models.scores import GradeImpact, ScoreSet
from app.domain.priority import PriorityInput, finding_priority, measure_priority
from app.domain.simulation import SimState, Simulator, impacts
from app.domain.simulation.measures import EffortConfig, EffortInput, Proposal, effort_points

MAX_PLAN_STEPS = 10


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


@dataclass(frozen=True)
class PlanTexts:
    statement: Callable[[int, str, str, int], str]
    """(number of measures, start grade, end grade, cumulative score delta) → statement."""
    empty: str


def _label(grade: Grade, start: Grade, delta: float) -> str:
    if grade != start:
        return grade.value
    points = int(round_half_up(delta, 0))
    return f"{grade.value} ({points:+d})" if points else grade.value


def plan(
    sim: Simulator,
    measures: Sequence[Measure],
    findings: Sequence[Finding],
    points: Mapping[str, float],
    texts: PlanTexts,
    max_steps: int = MAX_PLAN_STEPS,
) -> MeasurePlan:
    by_fp = {f.fingerprint: f for f in findings}
    base: ScoreSet = sim.baseline
    start_grade = base.overall.grade
    scale = sim.config.scale
    state = SimState()
    current = base
    remaining = list(measures)
    chosen: list[Measure] = []
    steps: list[PlanStep] = []
    path = [start_grade.value]
    while remaining and len(chosen) < max_steps:
        scored: list[tuple[float, float, str, Measure, SimState, ScoreSet]] = []
        for m in remaining:
            nxt = sim.apply(state, (m,))
            after = sim.score(nxt)
            delta = after.overall.score - current.overall.score
            scored.append((_priority(m, delta, _signals(m, by_fp)), delta, m.id, m, nxt, after))
        scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
        prio, delta, _, best, state_next, after = scored[0]
        if delta <= 0 or prio <= 0:
            break
        state, current = state_next, after
        remaining.remove(best)
        chosen.append(best)
        steps.append(PlanStep(rank=len(chosen), measure_id=best.id, cumulative_impact=impacts(base, current)))
        path.append(_label(current.overall.grade, start_grade, current.overall.score - base.overall.score))
        if scale.index(current.overall.grade) < scale.index(start_grade):
            break
    statement = (
        texts.statement(
            len(chosen),
            start_grade.value,
            current.overall.grade.value,
            int(round_half_up(current.overall.score - base.overall.score, 0)),
        )
        if chosen
        else texts.empty
    )
    if chosen:
        # the last entry is always the plain final grade (BE-24 reads ``grade_path[-1]`` as a ``Grade``);
        # the cumulative delta of the final step is part of the statement
        path[-1] = current.overall.grade.value
    ordered = chosen + sorted(remaining, key=lambda m: (-m.priority, m.id))
    return MeasurePlan(
        measures=tuple(ordered),
        steps=tuple(steps),
        grade_path=tuple(path) if chosen else (),
        statement=statement,
        matrix=matrix(ordered, points),
    )


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return 0.0
    return ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2


def matrix(measures: Sequence[Measure], points: Mapping[str, float]) -> tuple[MatrixPoint, ...]:
    """Impact/effort matrix [POC: ``ImpactEffort.tsx``]: quadrants split at the medians of the candidates;
    a measure without positive impact is never a quick win or big project."""
    values = [(m, round(overall_delta(m.expected_impact), 6), points.get(m.id, 0.0)) for m in measures]
    imp_mid = _median([v for _, v, _ in values if v > 0])
    eff_mid = _median([e for *_, e in values])
    result = []
    for m, imp, eff in values:
        high_impact = imp > 0 and imp >= imp_mid
        high_effort = eff > eff_mid
        quadrant: Literal["quick_win", "big_project", "fill_in", "thankless"] = (
            ("big_project" if high_effort else "quick_win")
            if high_impact
            else ("thankless" if high_effort else "fill_in")
        )
        result.append(MatrixPoint(measure_id=m.id, impact=imp, effort_points=eff, quadrant=quadrant))
    return tuple(result)
