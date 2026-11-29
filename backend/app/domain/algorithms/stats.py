"""Statistics shared by several modules (Abschnitt 15): percentile ranks, log normalization, Mann-Kendall,
Mann-Whitney U, bootstrap CI of the median shift, Spearman ρ, Shannon entropy, median/MAD band, Jaccard.

Seeded where random; ``None`` where a value is not determinable (Abschnitt 2.5: null is not 0).
"""

import bisect
import math
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from statistics import median as _median

import numpy as np
from scipy import stats as sps

MAD_SCALE = 1.4826
"""Consistency constant for the normal distribution (Rousseeuw & Croux 1993)."""


def percentile_ranks(values: Sequence[float]) -> list[float]:
    """Percentile rank of every value in (0, 1]: ``(count(< v) + 1) / n``; ties share the LOWER rank [MVP]."""
    n = len(values)
    if n == 0:
        return []
    ordered = sorted(values)
    return [(bisect.bisect_left(ordered, v) + 1) / n for v in values]


def percentile_rank(values: Sequence[float], value: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return (bisect.bisect_left(ordered, value) + 1) / len(ordered)


def log1p_normalize(values: Sequence[float]) -> list[float]:
    """``log1p(v) / log1p(max)`` in [0, 1]; all zeros stay zero."""
    if any(v < 0 for v in values):
        raise ValueError("log1p normalization needs non-negative values")
    top = max(values, default=0.0)
    if top == 0:
        return [0.0 for _ in values]
    denominator = math.log1p(top)
    return [math.log1p(v) / denominator for v in values]


@dataclass(frozen=True)
class MannKendall:
    s: int
    var_s: float
    z: float
    p: float
    tau: float
    trend: str
    """``increasing`` | ``decreasing`` | ``no_trend`` at the given alpha."""


def mann_kendall(series: Sequence[float], alpha: float = 0.05) -> MannKendall | None:
    """Mann-Kendall trend test with tie correction (Mann 1945, Kendall 1975). ``None`` for n < 3."""
    n = len(series)
    if n < 3:
        return None
    s = 0
    for i in range(n - 1):
        for j in range(i + 1, n):
            diff = series[j] - series[i]
            s += (diff > 0) - (diff < 0)
    ties: dict[float, int] = {}
    for value in series:
        ties[value] = ties.get(value, 0) + 1
    var_s = (n * (n - 1) * (2 * n + 5) - sum(t * (t - 1) * (2 * t + 5) for t in ties.values())) / 18
    if var_s <= 0:
        z = 0.0
    elif s > 0:
        z = (s - 1) / math.sqrt(var_s)
    elif s < 0:
        z = (s + 1) / math.sqrt(var_s)
    else:
        z = 0.0
    p = float(2 * (1 - sps.norm.cdf(abs(z))))
    tau = s / (n * (n - 1) / 2)
    trend = "no_trend" if p >= alpha else ("increasing" if z > 0 else "decreasing")
    return MannKendall(s=s, var_s=var_s, z=z, p=p, tau=tau, trend=trend)


def mann_whitney_u(a: Sequence[float], b: Sequence[float]) -> tuple[float, float] | None:
    """Two-sided Mann-Whitney U (Mann & Whitney 1947) → (U of ``a``, p). ``None`` if a sample is empty."""
    if not a or not b:
        return None
    result = sps.mannwhitneyu(list(a), list(b), alternative="two-sided", method="auto")
    return float(result.statistic), float(result.pvalue)


def bootstrap_median_shift(
    a: Sequence[float], b: Sequence[float], seed: int, resamples: int = 2000, alpha: float = 0.05
) -> tuple[float, float, float] | None:
    """Median(b) − median(a) with a percentile bootstrap CI (Efron 1979), seeded → (shift, low, high)."""
    if not a or not b:
        return None
    rng = np.random.default_rng(seed)
    arr_a, arr_b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    idx_a = rng.integers(0, len(arr_a), size=(resamples, len(arr_a)))
    idx_b = rng.integers(0, len(arr_b), size=(resamples, len(arr_b)))
    shifts = np.median(arr_b[idx_b], axis=1) - np.median(arr_a[idx_a], axis=1)
    low, high = np.quantile(shifts, [alpha / 2, 1 - alpha / 2])
    return float(np.median(arr_b) - np.median(arr_a)), float(low), float(high)


def spearman(x: Sequence[float], y: Sequence[float]) -> tuple[float, float] | None:
    """Spearman ρ and p-value (Spearman 1904); ``None`` for n < 3 or constant input."""
    if len(x) != len(y):
        raise ValueError("x and y must have the same length")
    if len(x) < 3 or len(set(x)) < 2 or len(set(y)) < 2:
        return None
    result = sps.spearmanr(list(x), list(y))
    return float(result.statistic), float(result.pvalue)


def shannon_entropy(counts: Iterable[float], normalized: bool = True) -> float | None:
    """Shannon entropy (Shannon 1948) in nats; normalized by ``ln(k)`` to [0, 1]. ``None`` without mass."""
    values = [c for c in counts if c > 0]
    total = sum(values)
    if total == 0:
        return None
    entropy = -sum((c / total) * math.log(c / total) for c in values)
    if not normalized:
        return entropy
    return entropy / math.log(len(values)) if len(values) > 1 else 0.0


def median(values: Sequence[float]) -> float | None:
    return float(_median(values)) if values else None


def mad(values: Sequence[float]) -> float | None:
    """Median absolute deviation (unscaled)."""
    center = median(values)
    if center is None:
        return None
    return float(_median([abs(v - center) for v in values]))


@dataclass(frozen=True)
class Band:
    median: float
    lower: float
    upper: float
    points: int


def baseline_band(values: Sequence[float], k: float = 2.0, min_relative: float = 0.05) -> Band | None:
    """Median ± max(k · 1.4826 · MAD, min_relative · |median|) [POC: ``baseline_band``]."""
    center = median(values)
    spread = mad(values)
    if center is None or spread is None:
        return None
    half_width = max(k * MAD_SCALE * spread, min_relative * abs(center))
    return Band(median=center, lower=center - half_width, upper=center + half_width, points=len(values))


def jaccard(a: Iterable[Hashable], b: Iterable[Hashable]) -> float:
    """|A ∩ B| / |A ∪ B|; two empty sets are identical (1.0)."""
    set_a, set_b = set(a), set(b)
    union = set_a | set_b
    return 1.0 if not union else len(set_a & set_b) / len(union)


MIN_RATE_EVENTS = 5


def rate_test(k1: int, e1: float, k2: int, e2: float) -> float | None:
    """One-sided exact conditional Poisson test that rate 1 (``k1`` events over exposure ``e1``) exceeds rate 2:
    ``binomtest(k1, k1 + k2, e1 / (e1 + e2), alternative="greater")``. ``None`` below ``MIN_RATE_EVENTS`` events or
    without exposure on both sides."""
    if k1 < 0 or k2 < 0 or e1 <= 0 or e2 <= 0 or k1 + k2 < MIN_RATE_EVENTS:
        return None
    return float(sps.binomtest(k1, k1 + k2, e1 / (e1 + e2), alternative="greater").pvalue)


def benjamini_hochberg(p_values: Sequence[float | None]) -> list[float | None]:
    """Benjamini-Hochberg adjusted q-values in input order; ``None`` entries stay ``None`` and do not count."""
    present = sorted((p, i) for i, p in enumerate(p_values) if p is not None)
    q: list[float | None] = [None] * len(p_values)
    m = len(present)
    running = 1.0
    for rank in range(m, 0, -1):
        p, index = present[rank - 1]
        running = min(running, p * m / rank)
        q[index] = min(1.0, running)
    return q
