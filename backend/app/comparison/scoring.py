"""Point-in-time comparison (BE-26): exact waterfall, score/metric deltas with noise band, distribution
significance and the verdict."""

from collections.abc import Mapping, Sequence

from app.comparison.config import CompareConfig
from app.domain.algorithms.stats import bootstrap_median_shift, mann_whitney_u, median
from app.domain.canonical import round_half_up
from app.domain.models.common import Dimension
from app.domain.models.comparison import MetricDelta, VerdictKind, Waterfall, WaterfallItem
from app.domain.models.scores import ScoreSet

DIGITS = 6


def _r(value: float) -> float:
    return round_half_up(value, DIGITS)


def _norm_weights(scores: ScoreSet) -> dict[Dimension, float]:
    """Profile weights renormalized to the rated dimensions (exactly what the overall rating uses, BE-21)."""
    rated = {
        d.dimension: scores.weights.get(d.dimension, 0.0) for d in scores.dimensions if d.rating is not None
    }
    total = sum(rated.values())
    if total <= 0:
        return {d: 1.0 / len(rated) for d in rated} if rated else {}
    return {d: w / total for d, w in rated.items()}


def waterfall(base: ScoreSet, head: ScoreSet) -> Waterfall:
    """Δoverall = Σ_d (w'_d,head · r_d,head − w'_d,base · r_d,base); with equal rated dimensions this is
    Σ_d w_d · Δrating_d. Contributions are rounded to 6 digits; the rounding residual goes to the largest item so
    the items sum *exactly* to ``head_rating − base_rating``."""
    wb, wh = _norm_weights(base), _norm_weights(head)
    items: list[WaterfallItem] = []
    for dim in Dimension:
        rb, rh = base.dimension(dim).rating, head.dimension(dim).rating
        contribution = wh.get(dim, 0.0) * (rh or 0.0) - wb.get(dim, 0.0) * (rb or 0.0)
        items.append(
            WaterfallItem(
                dimension=dim,
                weight=_r(wh.get(dim, wb.get(dim, 0.0))),
                delta_rating=_r(rh - rb) if rh is not None and rb is not None else 0.0,
                contribution=_r(contribution),
            )
        )
    delta = _r(head.overall.rating - base.overall.rating)
    residual = _r(delta - sum(i.contribution for i in items))
    if residual and items:
        idx = max(range(len(items)), key=lambda i: (abs(items[i].contribution), -i))
        items[idx] = items[idx].model_copy(update={"contribution": _r(items[idx].contribution + residual)})
    return Waterfall(base_rating=base.overall.rating, head_rating=head.overall.rating, items=tuple(items))


def delta(
    metric_id: str,
    base: float | None,
    head: float | None,
    noise: float,
    *,
    entity_id: str = "repo:",
    normalization: str | None = None,
) -> MetricDelta:
    """``None`` stays ``None`` (not comparable, never 0). Within noise: |Δ| ≤ noise · |base|."""
    if base is None or head is None:
        return MetricDelta(
            metric_id=metric_id,
            entity_id=entity_id,
            base=base,
            head=head,
            delta=None,
            normalization=normalization,
        )
    d = head - base
    relative = d / abs(base) if base else None
    within = abs(d) <= noise * abs(base) if base else d == 0
    return MetricDelta(
        metric_id=metric_id,
        entity_id=entity_id,
        base=_r(base),
        head=_r(head),
        delta=_r(d),
        relative=_r(relative) if relative is not None else None,
        normalization=normalization,
        within_noise=within,
    )


def dimension_deltas(base: ScoreSet, head: ScoreSet, cfg: CompareConfig) -> tuple[MetricDelta, ...]:
    result = [delta("overall", base.overall.score, head.overall.score, cfg.relative_noise)]
    for dim in Dimension:
        result.append(
            delta(dim.value, base.dimension(dim).score, head.dimension(dim).score, cfg.relative_noise)
        )
    return tuple(result)


def distribution_delta(
    metric_id: str, base: Sequence[float], head: Sequence[float], cfg: CompareConfig, seed: int
) -> MetricDelta:
    """Medians, Mann-Whitney-U p-value and the seeded bootstrap CI of the median shift; significant when
    p < alpha and the CI excludes 0."""
    mb, mh = median(base), median(head)
    d = delta(metric_id, mb, mh, cfg.relative_noise, normalization="median_per_function")
    test = mann_whitney_u(base, head)
    shift = bootstrap_median_shift(base, head, seed, cfg.bootstrap_resamples)
    if test is None or shift is None:
        return d
    p = test[1]
    _shift, low, high = shift
    significant = p < cfg.significance_alpha and (low > 0 or high < 0)
    return d.model_copy(
        update={
            "p_value": _r(p),
            "ci_low": _r(low),
            "ci_high": _r(high),
            "significant": significant,
            "within_noise": d.within_noise and not significant,
        }
    )


def metric_deltas(
    base: Mapping[str, float | None],
    head: Mapping[str, float | None],
    kloc_base: float | None,
    kloc_head: float | None,
    cfg: CompareConfig,
) -> list[MetricDelta]:
    """Repo-level metric deltas; count-like metrics are normalized per KLOC (else they grow with the repo)."""
    result: list[MetricDelta] = []
    for metric_id in sorted(set(base) | set(head)):
        b, h = base.get(metric_id), head.get(metric_id)
        if "count" in metric_id and kloc_base and kloc_head:
            result.append(
                delta(
                    metric_id,
                    b / kloc_base if b is not None else None,
                    h / kloc_head if h is not None else None,
                    cfg.relative_noise,
                    normalization="per_kloc",
                )
            )
        else:
            result.append(delta(metric_id, b, h, cfg.relative_noise))
    return result


def verdict_kind(
    base: ScoreSet, head: ScoreSet, dims: Sequence[MetricDelta], cfg: CompareConfig
) -> tuple[VerdictKind, bool]:
    """``improved``/``worsened`` outside the noise band of the overall score, ``mixed`` inside the band with ≥ 2
    dimensions moving outside their band in opposite directions, else ``unchanged``."""
    band = cfg.relative_noise * abs(base.overall.score)
    d = head.overall.score - base.overall.score
    if d > band:
        return "improved", True
    if d < -band:
        return "worsened", True
    moving = [x for x in dims if x.metric_id != "overall" and x.delta is not None and not x.within_noise]
    up = any(x.delta is not None and x.delta > 0 for x in moving)
    down = any(x.delta is not None and x.delta < 0 for x in moving)
    if len(moving) >= 2 and up and down:
        return "mixed", True
    return "unchanged", False
