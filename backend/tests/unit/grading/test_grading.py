"""BE-21 · acceptance (Abschnitt 26): monotonicity, linear aggregation, cap rule; ``analyze.scores`` on a fixture."""

from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from app.domain.grading import score, specs_from_catalog
from app.domain.grading.rating import piecewise_linear, risk_profile
from app.domain.models.common import Dimension, Grade
from app.domain.models.rules import RatingPoint, SubRatingSpec
from app.domain.models.scores import ScoreSet, ScoringInput
from app.pipeline.rules import load_rule_catalog
from app.steps.grading.scores import DEFAULT_GRADING, ScoresParams, ScoresStep
from tests.support import RULES_DIR, make_context

POINTS = tuple(
    RatingPoint(x=x, rating=r, source="heuristic:be-21")
    for x, r in ((0.0, 5.5), (0.05, 4.5), (0.15, 3.5), (0.3, 2.5), (0.5, 1.5), (0.8, 0.5))
)
share = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


@given(share, share)
def test_piecewise_linear_is_monotone(a: float, b: float) -> None:
    lo, hi = sorted((a, b))
    # lower_is_better points: a larger value never rates better
    assert piecewise_linear(POINTS, hi) <= piecewise_linear(POINTS, lo)


@given(st.tuples(share, share, share), st.integers(min_value=0, max_value=2), share)
def test_risk_profile_is_monotone(shares: tuple[float, float, float], category: int, extra: float) -> None:
    worse = list(shares)
    worse[category] = min(1.0, worse[category] + extra)
    assert risk_profile(worse) <= risk_profile(shares)
    assert 0.5 <= risk_profile(shares) <= 5.5


def test_risk_profile_matches_heitlager_bands() -> None:
    assert risk_profile((0.0, 0.0, 0.0)) == 5.5
    assert 2.5 <= risk_profile((0.35, 0.08, 0.0)) < 3.5  # ★★★ = [2.5, 3.5)
    assert risk_profile((0.6, 0.3, 0.2)) < 1.5  # ★


def _specs(*dims: Dimension) -> tuple[SubRatingSpec, ...]:
    return tuple(
        SubRatingSpec(id=f"m{i}", metric_id=f"m{i}", dimension=d, kind="piecewise_linear", points=POINTS)
        for i, d in enumerate(dims)
    )


@given(st.lists(share, min_size=2, max_size=2))
def test_dimension_rating_is_linear_mean_of_sub_ratings(values: list[float]) -> None:
    specs = _specs(Dimension.MODULARITY, Dimension.MODULARITY)
    result = score(ScoringInput(metrics={"m0": values[0], "m1": values[1]}), DEFAULT_GRADING, specs=specs)
    expected = (piecewise_linear(POINTS, values[0]) + piecewise_linear(POINTS, values[1])) / 2
    assert abs((result.dimension(Dimension.MODULARITY).rating or 0) - expected) < 1e-5


def test_missing_metric_lowers_confidence_and_is_not_zero() -> None:
    specs = _specs(Dimension.MODULARITY, Dimension.MODULARITY)
    dim = score(ScoringInput(metrics={"m0": 0.0}), DEFAULT_GRADING, specs=specs).dimension(
        Dimension.MODULARITY
    )
    assert (dim.rating, dim.confidence) == (5.5, 0.5)
    assert dim.sub_ratings[1].rating is None


def test_cap_by_weakest_dimension() -> None:
    ratings = dict.fromkeys(Dimension, 5.5) | {Dimension.SECURITY: 1.0}
    result = score(ScoringInput(metrics={f"rating:{d}": r for d, r in ratings.items()}), DEFAULT_GRADING)
    # weighted mean 4.83 would be A; security E caps the overall grade at D (one step better than E)
    assert (result.overall.grade, result.overall.capped) == (Grade.D, True)
    assert result.overall.cap_reason == "cap_by_weakest_dimension:security"


def test_scores_step_on_layered_java(tmp_path: Path) -> None:
    step = ScoresStep()
    result = step.run(make_context(step, "layered-java", tmp=tmp_path), ScoresParams())
    scores = result.artifacts["scores"]
    assert isinstance(scores, ScoreSet)
    modularity = scores.dimension(Dimension.MODULARITY)
    cycles = next(s for s in modularity.sub_ratings if s.metric_id == "grading.cycle_code_share")
    # 65 % of the code sits in the order ↔ payment cycle → between the 0.5 (1.5) and 0.8 (0.5) support points
    assert cycles.value == 0.651724 and cycles.rating is not None and 0.5 < cycles.rating < 1.5
    assert cycles.contributors == ("module:order", "module:payment")
    # OSV was not queried in the fixture: security stays unrated instead of a perfect score
    assert scores.dimension(Dimension.SECURITY).rating is None
    assert scores.weights_profile == "app"


def test_catalog_sub_ratings_are_monotone() -> None:
    catalog = load_rule_catalog(RULES_DIR)
    for spec in specs_from_catalog(catalog):
        if spec.kind != "piecewise_linear":
            continue
        ordered = sorted(spec.points, key=lambda p: p.x)
        ratings = [p.rating for p in ordered]
        direction = catalog.metric(spec.metric_id).direction
        expected = sorted(ratings) if direction == "higher_is_better" else sorted(ratings, reverse=True)
        assert ratings == expected, spec.id
