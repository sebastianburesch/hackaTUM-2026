"""Survival analysis (Abschnitt 15, BE-14/BE-26): Kaplan-Meier with right censoring (Kaplan & Meier 1958),
life table and the log-rank test (Mantel 1966)."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from scipy import stats as sps


@dataclass(frozen=True)
class KmPoint:
    time: float
    survival: float
    at_risk: int
    events: int
    censored: int


def _validate(durations: Sequence[float], events: Sequence[bool]) -> None:
    if len(durations) != len(events):
        raise ValueError("durations and events must have the same length")
    if any(d < 0 for d in durations):
        raise ValueError("durations must be >= 0")


def kaplan_meier(durations: Sequence[float], events: Sequence[bool]) -> list[KmPoint]:
    """Product-limit estimator. ``events[i]`` is ``True`` when the line was deleted/rewritten (event) and
    ``False`` when it was still alive at the end of observation (right-censored). The curve starts at
    ``(0, 1.0)`` and is monotonically non-increasing."""
    _validate(durations, events)
    n = len(durations)
    points = [KmPoint(time=0.0, survival=1.0, at_risk=n, events=0, censored=0)]
    if n == 0:
        return points
    by_time: dict[float, list[int]] = {}
    for duration, event in zip(durations, events, strict=True):
        counts = by_time.setdefault(float(duration), [0, 0])
        counts[0 if event else 1] += 1
    at_risk = n
    survival = 1.0
    for time in sorted(by_time):
        died, censored = by_time[time]
        if died:
            survival *= 1 - died / at_risk
        if time > 0 or died:
            points.append(
                KmPoint(time=time, survival=survival, at_risk=at_risk, events=died, censored=censored)
            )
        at_risk -= died + censored
    return points


def median_survival(curve: Sequence[KmPoint]) -> float | None:
    """First time the survival drops to ≤ 0.5; ``None`` if it never does."""
    for point in curve:
        if point.survival <= 0.5:
            return point.time
    return None


@dataclass(frozen=True)
class LifeTableRow:
    start: float
    end: float
    at_risk: int
    events: int
    censored: int
    survival: float


def life_table(durations: Sequence[float], events: Sequence[bool], interval: float) -> list[LifeTableRow]:
    """Actuarial life table with the usual half-interval adjustment for censored observations."""
    _validate(durations, events)
    if interval <= 0:
        raise ValueError("interval must be > 0")
    if not durations:
        return []
    rows: list[LifeTableRow] = []
    survival = 1.0
    remaining = list(zip(durations, events, strict=True))
    start = 0.0
    while remaining:
        end = start + interval
        died = sum(1 for d, e in remaining if d < end and e)
        censored = sum(1 for d, e in remaining if d < end and not e)
        at_risk = len(remaining)
        effective = at_risk - censored / 2
        if effective > 0:
            survival *= 1 - died / effective
        rows.append(LifeTableRow(start, end, at_risk, died, censored, survival))
        remaining = [(d, e) for d, e in remaining if d >= end]
        start = end
    return rows


@dataclass(frozen=True)
class LogRank:
    chi2: float
    p: float


def logrank_test(
    durations_a: Sequence[float],
    events_a: Sequence[bool],
    durations_b: Sequence[float],
    events_b: Sequence[bool],
) -> LogRank | None:
    """Two-sample log-rank test (Mantel 1966). ``None`` when there are no events at all."""
    _validate(durations_a, events_a)
    _validate(durations_b, events_b)
    times = sorted(
        {float(d) for d, e in zip(durations_a, events_a, strict=True) if e}
        | {float(d) for d, e in zip(durations_b, events_b, strict=True) if e}
    )
    if not times:
        return None
    observed_minus_expected = 0.0
    variance = 0.0
    for t in times:
        n_a = sum(1 for d in durations_a if d >= t)
        n_b = sum(1 for d in durations_b if d >= t)
        d_a = sum(1 for d, e in zip(durations_a, events_a, strict=True) if e and d == t)
        d_b = sum(1 for d, e in zip(durations_b, events_b, strict=True) if e and d == t)
        n, d = n_a + n_b, d_a + d_b
        if n <= 1:
            continue
        observed_minus_expected += d_a - d * n_a / n
        variance += d * (n_a / n) * (1 - n_a / n) * (n - d) / (n - 1)
    if variance <= 0:
        return None
    chi2 = observed_minus_expected**2 / variance
    return LogRank(chi2=chi2, p=float(sps.chi2.sf(chi2, df=1)))


def restricted_share(curve: Sequence[KmPoint], days: float) -> float:
    """Share of items that did NOT survive ``days`` (e.g. "kurzlebiger Code" after 14/28 days)."""
    survival = 1.0
    for point in curve:
        if point.time <= days:
            survival = point.survival
        else:
            break
    return 1.0 - survival if not math.isnan(survival) else 0.0
