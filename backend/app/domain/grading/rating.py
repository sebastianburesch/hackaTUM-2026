"""Rating functions of the grading model (BE-21): continuous ratings in [0.5, 5.5].

- ``piecewise_linear``: interpolation between the support points of a sub-rating (``rules/grading/*.yaml``);
  outside the points the rating is clamped to the first/last point.
- ``risk_profile``: SIG risk profiles after Heitlager et al. (2007) with linear interpolation inside each star band
  (continuous ratings as in Alves et al. 2011). Input are the code shares of the categories *moderate, high,
  very high* (the *low* share is implied).

Both are monotone: a better metric value never yields a worse rating (tested with hypothesis).
"""

import itertools
from collections.abc import Sequence

from app.domain.models.rules import RatingPoint
from app.domain.models.scores import RATING_MAX, RATING_MIN

RISK_PROFILE_TABLE: tuple[tuple[int, tuple[float, float, float]], ...] = (
    (5, (0.25, 0.00, 0.00)),
    (4, (0.30, 0.05, 0.00)),
    (3, (0.40, 0.10, 0.00)),
    (2, (0.50, 0.15, 0.05)),
)
"""Heitlager et al. (2007), Table "risk profile → rating": maximum relative code shares (moderate, high, very
high) per star rating; everything worse is ★ (1). [VERIFIZIEREN: checked against the paper's table II.]"""


def clamp(rating: float) -> float:
    return min(RATING_MAX, max(RATING_MIN, rating))


def piecewise_linear(points: Sequence[RatingPoint], x: float) -> float:
    if not points:
        raise ValueError("a piecewise-linear sub-rating needs at least one support point")
    ordered = sorted(points, key=lambda p: p.x)
    if x <= ordered[0].x:
        return clamp(ordered[0].rating)
    for left, right in itertools.pairwise(ordered):
        if x <= right.x:
            if right.x == left.x:
                return clamp(right.rating)
            t = (x - left.x) / (right.x - left.x)
            return clamp(left.rating + t * (right.rating - left.rating))
    return clamp(ordered[-1].rating)


def _excess(shares: Sequence[float], better: Sequence[float], worse: Sequence[float]) -> float:
    """How far (0..1) the profile has moved from the ``better`` thresholds towards the ``worse`` ones; the worst
    category decides. Categories whose threshold does not change between the bands only gate the band."""
    fraction = 0.0
    for share, lo, hi in zip(shares, better, worse, strict=True):
        if hi > lo and share > lo:
            fraction = max(fraction, min(1.0, (share - lo) / (hi - lo)))
    return fraction


def risk_profile(shares: Sequence[float]) -> float:
    """Continuous rating for the code shares (moderate, high, very high)."""
    if len(shares) != 3:
        raise ValueError("risk profile needs the shares of (moderate, high, very high)")
    profile = tuple(min(1.0, max(0.0, s)) for s in shares)
    # (stars, limits of this band, limits of the next better band): ★★★★★ interpolates from "nothing" to its limits
    previous: tuple[float, float, float] = (0.0, 0.0, 0.0)
    for stars, limits in RISK_PROFILE_TABLE:
        if all(s <= limit for s, limit in zip(profile, limits, strict=True)):
            return clamp(stars + 0.5 - _excess(profile, previous, limits))
        previous = limits
    return clamp(1.5 - _excess(profile, previous, (1.0, 1.0, 1.0)))
