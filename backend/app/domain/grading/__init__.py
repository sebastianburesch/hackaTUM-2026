"""The single scoring function (BE-21). Signature fixed by the backbone (Abschnitt 15):

    score(model: ScoringInput, config: GradingConfig, *, specs=()) -> ScoreSet

It is pure and used identically by ``analyze.scores``, simulation (BE-22), timeline (BE-25) and comparison
(BE-26). Duplicate implementations are forbidden. ``specs`` are the sub-rating definitions of all
``rules/grading/*.yaml`` files (``specs_from_catalog(ctx.rules)``); see CCR-0003 for moving them into the contract.

Model (ISO/IEC 25010-oriented, SIG-style):
- every sub-rating maps one repo-level metric (or a risk profile) to a continuous rating in [0.5, 5.5]
  (``rating.piecewise_linear`` / ``rating.risk_profile``); a missing metric gives ``rating=None`` and is never
  counted as 0 (Abschnitt 2.5);
- dimension rating = weighted mean of the available sub-ratings; confidence = available share of the weights;
- a pre-rated input ``rating:<dimension>`` (fixtures, imported ratings) replaces the computed dimension rating;
- overall rating = weighted mean of the rated dimensions with the profile weights (renormalized to the rated
  dimensions); overall confidence = weighted mean of the dimension confidences;
- cap rule (``cap_by_weakest_dimension``): the overall grade is at most one grade better than the weakest
  dimension [POC: ``overall_grade``].

Ratings aggregate linearly, which makes the score waterfall of BE-26 exact.
"""

from collections.abc import Iterable, Sequence

from app.domain.grading.rating import clamp, piecewise_linear, risk_profile
from app.domain.models.common import Dimension
from app.domain.models.rules import RuleCatalog, SubRatingSpec
from app.domain.models.scores import (
    DimensionScore,
    GradingConfig,
    OverallScore,
    ScoreSet,
    ScoringInput,
    SubRating,
    score_from_rating,
)

NEUTRAL_RATING = 3.0
"""Used only when no dimension is rated at all; the confidence is 0 then and the UI says so."""

PRE_RATED_PREFIX = "rating:"


def _r(value: float) -> float:
    return round(value, 6)


def specs_from_catalog(catalog: RuleCatalog) -> tuple[SubRatingSpec, ...]:
    """All sub-rating definitions of the rule catalog, in a deterministic order."""
    specs = [spec for grading in catalog.grading.values() for spec in grading.sub_ratings]
    return tuple(sorted(specs, key=lambda s: (s.dimension.value, s.id)))


def sub_rating(spec: SubRatingSpec, model: ScoringInput) -> SubRating:
    source = spec.points[0].source if spec.points else "heitlager2007"
    contributors = model.contributors.get(spec.metric_id, ())[:3]
    if spec.kind == "risk_profile":
        shares = model.distributions.get(spec.metric_id)
        value = None if shares is None else _r(sum(shares))
        rating = None if shares is None else _r(risk_profile(shares))
    else:
        value = model.metrics.get(spec.metric_id)
        rating = None if value is None else _r(piecewise_linear(spec.points, value))
    return SubRating(
        metric_id=spec.metric_id,
        value=value,
        rating=rating,
        weight=spec.weight,
        source=source,
        contributors=contributors,
    )


def _dimension(
    dim: Dimension, specs: Iterable[SubRatingSpec], model: ScoringInput, config: GradingConfig
) -> DimensionScore:
    subs = tuple(sub_rating(spec, model) for spec in specs if spec.dimension is dim)
    pre_rated = model.metrics.get(PRE_RATED_PREFIX + dim.value)
    if pre_rated is not None:
        rating: float | None = _r(clamp(pre_rated))
        confidence = 1.0
    else:
        total = sum(s.weight for s in subs)
        rated = [s for s in subs if s.rating is not None]
        weight = sum(s.weight for s in rated)
        rating = (
            _r(sum(s.weight * s.rating for s in rated if s.rating is not None) / weight) if weight else None
        )
        confidence = _r(weight / total) if total else 0.0
    if rating is None:
        return DimensionScore(dimension=dim, confidence=0.0, sub_ratings=subs)
    return DimensionScore(
        dimension=dim,
        rating=rating,
        score=_r(score_from_rating(rating)),
        grade=config.grade_for(rating),
        confidence=confidence,
        sub_ratings=subs,
    )


def _cap(
    config: GradingConfig, dimensions: Sequence[DimensionScore], overall_rating: float
) -> tuple[int, str | None]:
    """Index of the final grade in the scale and the cap reason (``None`` = not capped)."""
    index = config.scale.index(config.grade_for(overall_rating))
    rated = [d for d in dimensions if d.rating is not None]
    if not config.cap_by_weakest_dimension or not rated:
        return index, None
    weakest = min(rated, key=lambda d: (d.rating, d.dimension.value))
    assert weakest.rating is not None
    best_allowed = max(0, config.scale.index(config.grade_for(weakest.rating)) - 1)
    if index < best_allowed:
        return best_allowed, f"cap_by_weakest_dimension:{weakest.dimension.value}"
    return index, None


def score(model: ScoringInput, config: GradingConfig, *, specs: Sequence[SubRatingSpec] = ()) -> ScoreSet:
    dimensions = tuple(_dimension(dim, specs, model, config) for dim in Dimension)
    weights = config.profile_weights(model.weights_profile)
    rated = [(d, weights.get(d.dimension, 0.0)) for d in dimensions if d.rating is not None]
    total_weight = sum(weights.get(d, 0.0) for d in Dimension)
    rated_weight = sum(w for _, w in rated)
    if rated and rated_weight > 0:
        overall_rating = _r(sum(d.rating * w for d, w in rated if d.rating is not None) / rated_weight)
    elif rated:
        overall_rating = _r(sum(d.rating for d, _ in rated if d.rating is not None) / len(rated))
    else:
        overall_rating = NEUTRAL_RATING
    confidence = (
        _r(sum(d.confidence * weights.get(d.dimension, 0.0) for d in dimensions) / total_weight)
        if total_weight
        else 0.0
    )
    index, cap_reason = _cap(config, dimensions, overall_rating)
    overall = OverallScore(
        grade=config.scale[index],
        score=_r(score_from_rating(overall_rating)),
        rating=overall_rating,
        capped=cap_reason is not None,
        cap_reason=cap_reason,
        confidence=confidence,
    )
    return ScoreSet(
        overall=overall,
        dimensions=dimensions,
        weights_profile=model.weights_profile,
        weights=weights,
    )


__all__ = ["NEUTRAL_RATING", "score", "specs_from_catalog", "sub_rating"]
