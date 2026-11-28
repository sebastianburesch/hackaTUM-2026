"""Grades, ratings and the scoring contract (Abschnitt 11.5, BE-21)."""

from typing import Literal, Self

from pydantic import Field, model_validator

from app.domain.models.common import Dimension, Grade, Model, NonEmptyStr

RATING_MIN = 0.5
RATING_MAX = 5.5


def score_from_rating(rating: float) -> float:
    """Score 0–100 = (rating − 0.5) / 5 × 100 (BE-21)."""
    return (rating - RATING_MIN) / (RATING_MAX - RATING_MIN) * 100.0


class GradeImpact(Model):
    """Expected effect of a measure ("erwartete Wirkung (Simulation)")."""

    dimension: Dimension | Literal["overall"]
    from_grade: Grade
    to_grade: Grade
    from_score: float = Field(ge=0.0, le=100.0)
    to_score: float = Field(ge=0.0, le=100.0)

    @property
    def delta_score(self) -> float:
        return self.to_score - self.from_score


class Trend(Model):
    delta_score: float | None = None
    """``None`` = no comparable previous point (never 0, Abschnitt 2.5)."""
    direction: Literal["up", "down", "flat"] | None = None
    within_noise: bool = True
    """Arrows are only shown outside the noise band."""
    reference: str | None = None
    """What we compared with, e.g. a snapshot SHA or ``previous_analysis``."""


class SubRating(Model):
    metric_id: NonEmptyStr
    value: float | None
    rating: float | None = Field(default=None, ge=RATING_MIN, le=RATING_MAX)
    """``None`` = metric not available; lowers the confidence, never counted as 0."""
    weight: float = Field(default=1.0, ge=0.0)
    source: NonEmptyStr
    """Literature ID, ``benchmark:<calibration_id>`` or ``heuristic:<adr-id>``."""
    contributors: tuple[str, ...] = ()
    """Entity IDs that contribute most (top 3, shown in ``view.dimension.<d>``)."""


class DimensionScore(Model):
    dimension: Dimension
    rating: float | None = Field(default=None, ge=RATING_MIN, le=RATING_MAX)
    score: float | None = Field(default=None, ge=0.0, le=100.0)
    grade: Grade | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    sub_ratings: tuple[SubRating, ...] = ()
    trend: Trend = Field(default_factory=Trend)
    reason: str = ""
    """One sentence why (from text blocks)."""
    benchmark_percentile: float | None = Field(default=None, ge=0.0, le=1.0)
    """Only with calibration (OPS-01)."""

    @property
    def is_iso25010(self) -> bool:
        return self.dimension.is_iso25010


class OverallScore(Model):
    grade: Grade
    score: float = Field(ge=0.0, le=100.0)
    rating: float = Field(ge=RATING_MIN, le=RATING_MAX)
    capped: bool = False
    """``cap_by_weakest_dimension`` applied; the UI shows it."""
    cap_reason: str | None = None
    trend: Trend = Field(default_factory=Trend)
    verdict: str = ""
    """Verdict sentence (text block, BE-24)."""
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class ScoreSet(Model):
    overall: OverallScore
    dimensions: tuple[DimensionScore, ...]
    weights_profile: NonEmptyStr
    """Key in ``grading.weights`` (``app`` | ``library``)."""
    weights: dict[Dimension, float]

    @model_validator(mode="after")
    def _all_dimensions(self) -> Self:
        dims = [d.dimension for d in self.dimensions]
        if sorted(dims) != sorted(Dimension) or len(dims) != len(Dimension):
            raise ValueError("ScoreSet must contain each dimension exactly once")
        return self

    def dimension(self, dim: Dimension) -> DimensionScore:
        return next(d for d in self.dimensions if d.dimension is dim)


class GradeBand(Model):
    grade: Grade
    min_rating: float
    """Inclusive lower bound; the upper bound is the next band's ``min_rating`` (exclusive)."""


class GradingConfig(Model):
    """``grading`` block of ``pipeline.yaml``."""

    scale: tuple[Grade, ...] = (Grade.A, Grade.B, Grade.C, Grade.D, Grade.E)
    bands: tuple[GradeBand, ...] = (
        GradeBand(grade=Grade.A, min_rating=4.5),
        GradeBand(grade=Grade.B, min_rating=3.5),
        GradeBand(grade=Grade.C, min_rating=2.5),
        GradeBand(grade=Grade.D, min_rating=1.5),
        GradeBand(grade=Grade.E, min_rating=0.5),
    )
    cap_by_weakest_dimension: bool = True
    weights: dict[str, dict[Dimension, float]]

    def grade_for(self, rating: float) -> Grade:
        for band in sorted(self.bands, key=lambda b: -b.min_rating):
            if rating >= band.min_rating:
                return band.grade
        return self.bands[-1].grade

    def profile_weights(self, profile: str) -> dict[Dimension, float]:
        return self.weights.get(profile) or self.weights["app"]


class ScoringInput(Model):
    """Everything the pure scoring function needs. Built by ``analyze.scores`` (BE-21) from artifacts and
    reused unchanged by simulation (BE-22), timeline (BE-25) and comparison (BE-26)."""

    metrics: dict[str, float | None]
    """Repo-level metric values by metric ID; ``None`` = not determinable."""
    distributions: dict[str, tuple[float, ...]] = Field(default_factory=dict)
    """Risk-profile inputs (e.g. LOC share per SIG category) by metric ID."""
    weights_profile: str = "app"
    contributors: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    """Metric ID → entity IDs that contribute most."""
