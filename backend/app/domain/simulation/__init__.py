"""Measure simulation (BE-22).

Every measure is a *transformation of the analysis model* (``transformations``); afterwards the model is re-scored
with the same scoring function (BE-21, ``app.domain.grading.score``). The result is a ``GradeImpact`` per dimension
and overall ("erwartete Wirkung (Simulation)").

- ``model``: ``SimContext`` (facts of one analysis), ``SimState`` (applied measures), ``derive`` (new ScoringInput)
- ``transformations``: one transformation per ``MeasureType`` (``TRANSFORMATIONS``)
- ``measures``: measure candidates per finding, effort heuristic
- ``planner``: greedy plan with re-simulation, grade path and impact/effort matrix
- ``simgraph``: refactoring simulator payload (parity with ``frontend/src/features/simulator/sim.ts``)
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from app.domain.grading import score
from app.domain.models.common import Dimension, Grade
from app.domain.models.measures import Measure, MeasureType
from app.domain.models.rules import SubRatingSpec
from app.domain.models.scores import GradeImpact, GradingConfig, ScoreSet, ScoringInput
from app.domain.simulation.model import SimContext, SimState, derive
from app.domain.simulation.transformations import TRANSFORMATIONS, Transformation

__all__ = [
    "TRANSFORMATIONS",
    "SimContext",
    "SimState",
    "Simulator",
    "Transformation",
    "impacts",
    "simulate",
]


def impacts(before: ScoreSet, after: ScoreSet) -> tuple[GradeImpact, ...]:
    """Overall impact plus every rated dimension whose score changes."""
    result = [
        GradeImpact(
            dimension="overall",
            from_grade=before.overall.grade,
            to_grade=after.overall.grade,
            from_score=before.overall.score,
            to_score=after.overall.score,
        )
    ]
    for dim in Dimension:
        b, a = before.dimension(dim), after.dimension(dim)
        if b.score is None or a.score is None or b.grade is None or a.grade is None:
            continue
        if a.score != b.score:
            result.append(
                GradeImpact(
                    dimension=dim,
                    from_grade=Grade(b.grade),
                    to_grade=Grade(a.grade),
                    from_score=b.score,
                    to_score=a.score,
                )
            )
    return tuple(result)


@dataclass(frozen=True)
class Simulator:
    """Re-scores transformed models; the baseline is the unmodified ``ScoringInput``."""

    context: SimContext
    base: ScoringInput
    config: GradingConfig
    specs: Sequence[SubRatingSpec] = ()
    transformations: Mapping[MeasureType, Transformation] = field(default_factory=lambda: TRANSFORMATIONS)

    def apply(self, state: SimState, measures: Sequence[Measure]) -> SimState:
        """Raises ``KeyError`` for measure types without a transformation (never silently 0)."""
        for measure in measures:
            state = self.transformations[measure.type](self.context, state, measure)
        return state

    def score(self, state: SimState) -> ScoreSet:
        return score(derive(self.context, self.base, state), self.config, specs=self.specs)

    @property
    def baseline(self) -> ScoreSet:
        return self.score(SimState())

    def simulate(self, measures: Sequence[Measure], state: SimState | None = None) -> tuple[GradeImpact, ...]:
        start = state or SimState()
        return impacts(self.score(start), self.score(self.apply(start, measures)))


def simulate(
    model: ScoringInput,
    measures: tuple[Measure, ...],
    config: GradingConfig,
    *,
    context: SimContext | None = None,
    specs: Sequence[SubRatingSpec] = (),
) -> tuple[GradeImpact, ...]:
    """Apply ``measures`` in order and return the impacts versus the unmodified model."""
    return Simulator(context or SimContext(), model, config, specs).simulate(measures)
