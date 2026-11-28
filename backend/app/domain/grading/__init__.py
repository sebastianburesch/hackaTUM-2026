"""The single scoring function (BE-21). Signature fixed by the backbone (Abschnitt 15):

    score(model: ScoringInput, config: GradingConfig) -> ScoreSet

It is pure and used identically by ``analyze.scores``, simulation (BE-22), timeline (BE-25) and comparison
(BE-26). Duplicate implementations are forbidden.

Backbone placeholder (until BE-21 delivers sub-ratings): dimension ratings are taken from the metrics
``rating:<dimension>`` if present; the overall rating is the *equally weighted* mean of the available
dimension ratings, then the cap rule is applied. Missing dimensions lower the confidence and stay ``None``.
"""

from app.domain.models.common import Dimension
from app.domain.models.scores import (
    RATING_MAX,
    RATING_MIN,
    DimensionScore,
    GradingConfig,
    OverallScore,
    ScoreSet,
    ScoringInput,
    score_from_rating,
)

NEUTRAL_RATING = 3.0
"""Used only when no dimension is rated at all; the confidence is 0 then and the UI says so."""


def _clamp_rating(value: float) -> float:
    return min(RATING_MAX, max(RATING_MIN, value))


def _grade_index(config: GradingConfig, rating: float) -> int:
    return config.scale.index(config.grade_for(rating))


def score(model: ScoringInput, config: GradingConfig) -> ScoreSet:
    dimensions: list[DimensionScore] = []
    rated: list[float] = []
    for dim in Dimension:
        raw = model.metrics.get(f"rating:{dim.value}")
        if raw is None:
            dimensions.append(DimensionScore(dimension=dim, confidence=0.0))
            continue
        rating = _clamp_rating(raw)
        rated.append(rating)
        dimensions.append(
            DimensionScore(
                dimension=dim,
                rating=rating,
                score=score_from_rating(rating),
                grade=config.grade_for(rating),
                confidence=1.0,
            )
        )

    weights = config.profile_weights(model.weights_profile)
    if rated:
        overall_rating = sum(rated) / len(rated)
        confidence = len(rated) / len(Dimension)
    else:
        overall_rating = NEUTRAL_RATING
        confidence = 0.0

    grade = config.grade_for(overall_rating)
    capped = False
    cap_reason: str | None = None
    if config.cap_by_weakest_dimension and rated:
        weakest = min(rated)
        weakest_index = _grade_index(config, weakest)
        best_allowed_index = max(0, weakest_index - 1)
        if config.scale.index(grade) < best_allowed_index:
            grade = config.scale[best_allowed_index]
            capped = True
            weakest_dim = next(d.dimension for d in dimensions if d.rating == weakest)
            cap_reason = f"cap_by_weakest_dimension:{weakest_dim.value}"

    overall = OverallScore(
        grade=grade,
        score=score_from_rating(overall_rating),
        rating=overall_rating,
        capped=capped,
        cap_reason=cap_reason,
        confidence=confidence,
    )
    return ScoreSet(
        overall=overall,
        dimensions=tuple(dimensions),
        weights_profile=model.weights_profile,
        weights=weights,
    )
