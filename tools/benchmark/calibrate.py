"""Benchmark calibration (OPS-01) – pure functions, no backend imports (testable without the stack).

Methods
- Per-unit risk thresholds after Alves, Ypma & Visser (2010) ``alves2010``: every unit (function) is weighted by its
  share of the code lines of its system, so each system contributes the same total weight; the 70th/80th/90th
  LOC-weighted percentiles become the ``moderate`` / ``high`` / ``very_high`` limits.
- Rating of risk profiles after Alves, Correia & Visser (2011) ``alves2011``, simplified [VERIFIZIEREN]: the
  cumulative risk shares of the benchmark systems are cut at the system quantiles 5/35/65/95 %, so that
  5 / 30 / 30 / 30 / 5 % of the systems land in rating bands 5…1 (the paper's iterative optimisation is not
  reproduced).
- Repo-level sub-ratings (``rules/grading/model.yaml``): the same 5/30/30/30/5 split applied to each metric's
  distribution over the benchmark systems; the direction is taken from the existing support points.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

RISK_QUANTILES = (0.70, 0.80, 0.90)
RISK_LABELS = ("moderate", "high", "very_high")
SYSTEM_QUANTILES = (0.05, 0.35, 0.65, 0.95)
"""5 % of the systems at or better than the first cut (rating ≥ 4.5), then 30/30/30 %, the worst 5 % below 1.5."""
BAND_RATINGS = (4.5, 3.5, 2.5, 1.5)
RATING_MIN, RATING_MAX = 0.5, 5.5
MIN_SYSTEMS = 10
"""Below this a metric keeps its heuristic start values (reported under ``skipped``)."""


@dataclass
class SystemSample:
    """What one benchmark analysis contributes."""

    name: str
    url: str
    language: str
    size_class: str
    sha: str
    loc: int
    units: Mapping[str, Sequence[tuple[float, int]]] = field(default_factory=dict)
    """Risk metric (``unit_complexity``, ``unit_size``) → [(value, code lines)] per function."""
    metrics: Mapping[str, float | None] = field(default_factory=dict)
    """Sub-rating metric id → repo-level value (``None`` = not available)."""
    dimensions: Mapping[str, float | None] = field(default_factory=dict)
    """Dimension → score 0–100."""


def _r(value: float) -> float:
    return round(float(value), 6)


def quantile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolated quantile of an ascending sequence (type 7, like numpy's default)."""
    if not sorted_values:
        raise ValueError("empty sample")
    pos = (len(sorted_values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def weighted_quantiles(samples: Iterable[Sequence[tuple[float, int]]], qs: Sequence[float]) -> list[float]:
    """Alves 2010: LOC-weighted quantiles where every system has total weight 1.

    ``samples`` holds one [(value, lines)] list per system. Returns the smallest value whose cumulative weight
    reaches ``q`` of the total weight, for every q.
    """
    weighted: list[tuple[float, float]] = []
    systems = 0
    for units in samples:
        total = sum(lines for _, lines in units if lines > 0)
        if total <= 0:
            continue
        systems += 1
        weighted.extend((value, lines / total) for value, lines in units if lines > 0)
    if not weighted:
        raise ValueError("no weighted units")
    weighted.sort(key=lambda item: item[0])
    result: list[float] = []
    for q in qs:
        target = q * systems
        acc = 0.0
        chosen = weighted[-1][0]
        for value, weight in weighted:
            acc += weight
            if acc >= target - 1e-12:
                chosen = value
                break
        result.append(chosen)
    return result


def risk_thresholds(systems: Sequence[SystemSample], metric: str) -> dict[str, float] | None:
    samples = [s.units.get(metric, ()) for s in systems]
    if sum(1 for units in samples if units) < MIN_SYSTEMS:
        return None
    values = weighted_quantiles(samples, RISK_QUANTILES)
    return {label: _r(v) for label, v in zip(RISK_LABELS, values, strict=True)}


def risk_profile(units: Sequence[tuple[float, int]], limits: Mapping[str, float]) -> dict[str, float]:
    """Cumulative code-line shares above each limit (``moderate`` = share of lines in moderate risk or worse)."""
    total = sum(lines for _, lines in units if lines > 0)
    if total <= 0:
        return dict.fromkeys(RISK_LABELS, 0.0)
    return {
        label: _r(sum(lines for value, lines in units if value > limits[label] and lines > 0) / total)
        for label in RISK_LABELS
    }


def profile_ratings(
    systems: Sequence[SystemSample], metric: str, limits: Mapping[str, float]
) -> dict[str, list[float]] | None:
    """Alves 2011 (simplified): per cumulative risk category the maximum share allowed for ratings 5…2."""
    profiles = [risk_profile(s.units[metric], limits) for s in systems if s.units.get(metric)]
    if len(profiles) < MIN_SYSTEMS:
        return None
    return {
        label: [_r(quantile(sorted(p[label] for p in profiles), q)) for q in SYSTEM_QUANTILES]
        for label in RISK_LABELS
    }


def lower_is_better(points: Sequence[Mapping[str, float]]) -> bool:
    """Direction of an existing piecewise-linear sub-rating: ratings fall with x → lower is better."""
    ordered = sorted(points, key=lambda p: p["x"])
    return ordered[0]["rating"] >= ordered[-1]["rating"]


def calibrated_points(
    values: Sequence[float], *, lower_better: bool, source: str
) -> list[dict[str, float | str]] | None:
    """Support points so that 5/30/30/30/5 % of the benchmark systems land in the rating bands 5…1."""
    data = sorted(values)
    if len(data) < MIN_SYSTEMS or data[0] == data[-1]:
        return None
    if lower_better:
        anchors = [(data[0], RATING_MAX)]
        anchors += [
            (quantile(data, q), rating) for q, rating in zip(SYSTEM_QUANTILES, BAND_RATINGS, strict=True)
        ]
        anchors.append((data[-1], RATING_MIN))
    else:
        anchors = [(data[0], RATING_MIN)]
        anchors += [
            (quantile(data, 1 - q), rating)
            for q, rating in zip(reversed(SYSTEM_QUANTILES), reversed(BAND_RATINGS), strict=True)
        ]
        anchors.append((data[-1], RATING_MAX))
    points: list[dict[str, float | str]] = []
    for x, rating in anchors:
        if points and _r(x) <= float(points[-1]["x"]):
            continue  # ties collapse; piecewise-linear points need strictly increasing x
        points.append({"x": _r(x), "rating": rating, "source": source})
    return points if len(points) >= 2 else None


def percentile_of(value: float, distribution: Sequence[float], *, lower_better: bool) -> float:
    """Share of benchmark systems that are worse than ``value`` ("besser als X %")."""
    if not distribution:
        raise ValueError("empty distribution")
    worse = sum(1 for d in distribution if (d > value if lower_better else d < value))
    return _r(worse / len(distribution))


def calibration_id(systems: Sequence[SystemSample], config_hash: str) -> str:
    digest = hashlib.sha256(
        json.dumps([[s.url, s.sha] for s in sorted(systems, key=lambda s: s.url)] + [config_hash]).encode()
    ).hexdigest()
    return f"bench-{digest[:10]}"


def build_calibration(
    systems: Sequence[SystemSample],
    sub_ratings: Sequence[Mapping[str, object]],
    *,
    config_hash: str,
    generated_on: str,
) -> dict[str, object]:
    """The content of ``rules/grading/calibration.json`` (deterministic for the same corpus and config)."""
    cid = calibration_id(systems, config_hash)
    source = f"benchmark:{cid}"
    skipped: dict[str, str] = {}

    thresholds: dict[str, object] = {}
    ratings: dict[str, object] = {}
    for metric in ("unit_complexity", "unit_size"):
        limits = risk_thresholds(systems, metric)
        if limits is None:
            skipped[f"risk:{metric}"] = f"fewer than {MIN_SYSTEMS} systems with function data"
            continue
        thresholds[metric] = {**limits, "source": source, "method": "alves2010"}
        bands = profile_ratings(systems, metric, limits)
        if bands is not None:
            ratings[metric] = {
                "max_share": bands,
                "ratings": list(BAND_RATINGS),
                "source": source,
                "method": "alves2011",
            }

    calibrated: dict[str, object] = {}
    distributions: dict[str, list[float]] = {}
    for spec in sub_ratings:
        sid, metric_id = str(spec["id"]), str(spec["metric_id"])
        raw_points = spec.get("points")
        if spec.get("kind") != "piecewise_linear" or not isinstance(raw_points, list) or not raw_points:
            skipped[sid] = "not a piecewise-linear sub-rating"
            continue
        values = [v for s in systems if (v := s.metrics.get(metric_id)) is not None]
        lower_better = lower_is_better(raw_points)
        points = calibrated_points(values, lower_better=lower_better, source=source)
        if points is None:
            skipped[sid] = f"{len(values)} systems with a value (need {MIN_SYSTEMS}, not all equal)"
            continue
        calibrated[sid] = {
            "metric_id": metric_id,
            "direction": "lower_is_better" if lower_better else "higher_is_better",
            "n": len(values),
            "points": points,
        }
        distributions[f"metric:{metric_id}"] = [_r(v) for v in sorted(values)]

    dims = sorted({d for s in systems for d in s.dimensions})
    for dim in dims:
        scores = [v for s in systems if (v := s.dimensions.get(dim)) is not None]
        if scores:
            distributions[f"dimension:{dim}"] = [_r(v) for v in sorted(scores)]

    by_lang: dict[str, int] = {}
    for s in systems:
        by_lang[s.language] = by_lang.get(s.language, 0) + 1
    return {
        "calibration_id": cid,
        "generated_on": generated_on,
        "config_hash": config_hash,
        "methods": {
            "risk_thresholds": "alves2010 (LOC-weighted 70/80/90 % quantiles, equal weight per system)",
            "risk_profile_ratings": "alves2011 simplified [VERIFIZIEREN]: system quantiles 5/35/65/95 %",
            "sub_ratings": "5/30/30/30/5 % of the benchmark systems per rating band 5…1",
        },
        "corpus": {
            "systems": len(systems),
            "by_language": dict(sorted(by_lang.items())),
            "repos": [
                {"url": s.url, "language": s.language, "size_class": s.size_class, "sha": s.sha, "loc": s.loc}
                for s in sorted(systems, key=lambda s: s.url)
            ],
        },
        "risk_thresholds": thresholds,
        "risk_profile_ratings": ratings,
        "sub_ratings": dict(sorted(calibrated.items())),
        "distributions": dict(sorted(distributions.items())),
        "skipped": dict(sorted(skipped.items())),
    }
