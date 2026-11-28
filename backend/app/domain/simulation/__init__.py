"""Measure simulation (BE-22). Signature and generic driver fixed by the backbone.

Every measure is a *transformation of the analysis model*; afterwards the model is re-scored with the
same scoring function (BE-21). The result is a ``GradeImpact`` per dimension and overall
("erwartete Wirkung (Simulation)").

BE-22 registers concrete transformations in ``TRANSFORMATIONS`` (one per ``MeasureType``).
"""

from collections.abc import Mapping
from typing import Protocol

from app.domain.grading import score
from app.domain.models.common import Dimension, Grade
from app.domain.models.measures import Measure, MeasureType
from app.domain.models.scores import GradeImpact, GradingConfig, ScoreSet, ScoringInput


class Transformation(Protocol):
    """Pure: returns a new ``ScoringInput`` reflecting the model after applying the measure."""

    def __call__(self, model: ScoringInput, measure: Measure) -> ScoringInput: ...


TRANSFORMATIONS: Mapping[MeasureType, Transformation] = {}


def _impacts(before: ScoreSet, after: ScoreSet) -> tuple[GradeImpact, ...]:
    impacts = [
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
            impacts.append(
                GradeImpact(
                    dimension=dim,
                    from_grade=Grade(b.grade),
                    to_grade=Grade(a.grade),
                    from_score=b.score,
                    to_score=a.score,
                )
            )
    return tuple(impacts)


def simulate(
    model: ScoringInput,
    measures: tuple[Measure, ...],
    config: GradingConfig,
    transformations: Mapping[MeasureType, Transformation] = TRANSFORMATIONS,
) -> tuple[GradeImpact, ...]:
    """Apply ``measures`` in order and return the impacts versus the unmodified model.

    Raises ``KeyError`` for measure types without a registered transformation (never silently 0)."""
    before = score(model, config)
    transformed = model
    for measure in measures:
        transformed = transformations[measure.type](transformed, measure)
    return _impacts(before, score(transformed, config))
