"""Period comparison and the "KI-Ära-Risiko" panel (BE-26 bonus "Better or worse after AI?") [POC: ``diff.py``].

Window A = the same length before base, window B = base … head (default at most 12 months each). Every signal is
shown on its own with its evidence – there is **no** opaque single score – and is worded as "Indiz" (Abschnitt
2.5). Missing inputs give ``None`` (never 0).
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from app.comparison.config import CompareConfig
from app.domain.algorithms.stats import median
from app.domain.models.analysis import (
    HotspotTable,
    MonthlyProcess,
    NearDuplicateIndex,
    ProcessMetrics,
    StyleProfile,
    SurvivalCurves,
)
from app.domain.models.comparison import EraIndicators, EraSignal
from app.domain.models.history import CommitLog, CommitRecord
from app.domain.models.parse import UniversalIndex

Direction = Literal["better", "worse", "neutral"]


@dataclass(frozen=True)
class EraInputs:
    commits: CommitLog | None
    process: ProcessMetrics | None
    survival: SurvivalCurves | None
    near_base: NearDuplicateIndex | None
    near_head: NearDuplicateIndex | None
    universal_base: UniversalIndex | None
    universal_head: UniversalIndex | None
    style_base: StyleProfile | None
    style_head: StyleProfile | None
    hotspots_base: HotspotTable | None
    hotspots_head: HotspotTable | None
    cross_share_base: float | None
    cross_share_head: float | None
    cross_sites_base: float | None
    cross_sites_head: float | None


def windows(
    base_date: datetime, head_date: datetime, days: int
) -> tuple[tuple[datetime, datetime], tuple[datetime, datetime]]:
    start_b = max(base_date, head_date - timedelta(days=days))
    length = head_date - start_b
    if length <= timedelta(0):
        length = timedelta(days=days)
    return (base_date - length, base_date), (start_b, head_date)


def _in(c: CommitRecord, window: tuple[datetime, datetime]) -> bool:
    return window[0] <= c.committer_date < window[1] or (c.committer_date == window[1])


def _human(commits: Iterable[CommitRecord], window: tuple[datetime, datetime]) -> list[CommitRecord]:
    return [c for c in commits if _in(c, window) and not c.is_bot and not c.is_merge]


def _dir(before: float | None, after: float | None, higher_is_worse: bool | None) -> Direction | None:
    if before is None or after is None:
        return None
    if higher_is_worse is None or after == before:
        return "neutral"
    worse = after > before if higher_is_worse else after < before
    return "worse" if worse else "better"


def _round(value: float | None) -> float | None:
    return round(value, 6) if value is not None else None


def _months(process: ProcessMetrics | None, window: tuple[datetime, datetime]) -> list[MonthlyProcess]:
    if process is None:
        return []
    lo, hi = window[0].strftime("%Y-%m"), window[1].strftime("%Y-%m")
    return [m for m in process.months if lo <= m.month <= hi]


def _weighted(
    months: Sequence[MonthlyProcess], pick: Callable[[MonthlyProcess], float | None]
) -> float | None:
    pairs = [(pick(m), m.commits) for m in months]
    values = [(v, max(1, n)) for v, n in pairs if v is not None]
    if not values:
        return None
    return sum(v * n for v, n in values) / sum(n for _, n in values)


def _changed_files(commits: Sequence[CommitRecord]) -> set[str]:
    return {f.path for c in commits for f in c.files}


def _near_rate(
    near: NearDuplicateIndex | None, universal: UniversalIndex | None, files: set[str]
) -> float | None:
    """Near-duplicate pairs touching a changed file per 1,000 functions in the changed files."""
    if near is None or universal is None or not files:
        return None
    functions = sum(len(f.functions) for f in universal.files if f.path in files)
    if functions == 0:
        return None
    pairs = sum(1 for p in near.pairs if p.a.path in files or p.b.path in files)
    return pairs / functions * 1000


def _style_deviation(style: StyleProfile | None, files: set[str]) -> float | None:
    if style is None or not files:
        return None
    devs = {d.path: d.deviation_share for d in style.deviations}
    return sum(devs.get(f, 0.0) for f in files) / len(files)


def _top_files(table: HotspotTable | None, share: float) -> tuple[set[str], dict[str, float]]:
    if table is None or not table.hotspots:
        return set(), {}
    n = len(table.hotspots)
    pct = {h.file_id: 1.0 - (h.rank - 1) / n for h in table.hotspots}
    cut = max(1, round(n * share))
    return {h.file_id for h in table.hotspots if h.rank <= cut}, pct


def indicators(
    inputs: EraInputs, base_date: datetime, head_date: datetime, cfg: CompareConfig
) -> EraIndicators:
    win_a, win_b = windows(base_date, head_date, cfg.window_days)
    commits = inputs.commits.commits if inputs.commits else ()
    a, b = _human(commits, win_a), _human(commits, win_b)
    signals: list[EraSignal] = []

    def add(
        sid: str, label: str, before: float | None, after: float | None, worse: bool | None, evidence: str
    ) -> None:
        signals.append(
            EraSignal(
                id=sid,
                label=label,
                before=_round(before),
                after=_round(after),
                direction=_dir(before, after, worse),
                evidence=evidence,
            )
        )

    def size(c: CommitRecord) -> int:
        return sum((f.added or 0) + (f.deleted or 0) for f in c.files)

    if inputs.commits is not None:
        add(
            "commit_size",
            "Commit-Größe (Median geänderter Zeilen)",
            median([size(c) for c in a if not c.is_mass_change]),
            median([size(c) for c in b if not c.is_mass_change]),
            True,
            f"{len(a)} Commits in Fenster A, {len(b)} in Fenster B (ohne Bots, Merges, Massen-Commits).",
        )
        hits_a = [c for c in a if cfg.markers.matches(c.subject, [(t.key, t.value) for t in c.trailers])]
        hits_b = [c for c in b if cfg.markers.matches(c.subject, [(t.key, t.value) for t in c.trailers])]
        add(
            "ai_markers",
            "KI-Marker in Commits (Anteil)",
            len(hits_a) / len(a) if a else None,
            len(hits_b) / len(b) if b else None,
            None,
            f"{len(hits_a)} bzw. {len(hits_b)} Commits mit Co-authored-by-Trailer oder Signatur eines KI-Tools – "
            "ein Indiz, kein Beweis; fehlende Marker sagen nichts aus.",
        )
    ma, mb = _months(inputs.process, win_a), _months(inputs.process, win_b)
    for sid, label, pick, worse in (
        ("rework", "Rework-Rate (innerhalb 21 Tagen umgeschrieben)", lambda m: m.rework_rate, True),
        (
            "change_amplification",
            "Change Amplification (Median)",
            lambda m: m.change_amplification_median,
            True,
        ),
        ("change_entropy", "Change Entropy", lambda m: m.change_entropy, True),
        (
            "missing_tests",
            "Produktivänderungen ohne Teständerung",
            lambda m: m.production_without_tests_share,
            True,
        ),
        ("test_coevolution", "Test-Koevolution", lambda m: m.test_coevolution, False),
        ("large_commits", "Anteil großer Commits", lambda m: m.large_commit_share, True),
    ):
        if inputs.process is not None:
            add(
                sid,
                label,
                _weighted(ma, pick),
                _weighted(mb, pick),
                worse,
                f"Monatswerte aus evolution.process ({len(ma)} vs. {len(mb)} Monate).",
            )
    files_a, files_b = _changed_files(a), _changed_files(b)
    add(
        "near_duplicates",
        "Beinahe-Duplikate in neuem Code (pro 1.000 Funktionen)",
        _near_rate(inputs.near_base, inputs.universal_base, files_a),
        _near_rate(inputs.near_head, inputs.universal_head, files_b),
        True,
        f"MinHash-Paare (Jaccard ≥ Schwelle) mit Funktionen in {len(files_a)} bzw. {len(files_b)} geänderten Dateien.",
    )
    add(
        "style_deviation",
        "Stil-Abweichung im neuen Code",
        _style_deviation(inputs.style_base, files_a),
        _style_deviation(inputs.style_head, files_b),
        True,
        "Mittlere Abweichung vom dominanten Stil der in den Fenstern geänderten Dateien.",
    )
    add(
        "convention_entropy",
        "Konventions-Entropie",
        inputs.style_base.convention_entropy if inputs.style_base else None,
        inputs.style_head.convention_entropy if inputs.style_head else None,
        True,
        "quality.style an base bzw. head.",
    )
    added_b = sum((f.added or 0) for c in b for f in c.files)
    new_cross = (
        (inputs.cross_sites_head - inputs.cross_sites_base)
        if inputs.cross_sites_head is not None and inputs.cross_sites_base is not None
        else None
    )
    add(
        "erosion_speed",
        "Erosionsgeschwindigkeit (Anteil modulübergreifender Kanten)",
        inputs.cross_share_base,
        inputs.cross_share_head,
        True,
        (
            f"{new_cross:+.0f} modulübergreifende Import-Stellen bei {added_b} hinzugefügten Zeilen"
            + (
                f" ({new_cross / added_b * 1000:.1f} pro 1.000 Zeilen)."
                if added_b and new_cross is not None
                else "."
            )
        )
        if new_cross is not None
        else "Modulkanten nicht auf beiden Seiten verfügbar.",
    )
    if inputs.survival is not None:
        curves = sorted(inputs.survival.curves, key=lambda c: c.cohort)
        before = next((c for c in curves if "before" in c.cohort), curves[0] if len(curves) > 1 else None)
        after = next((c for c in curves if "after" in c.cohort), curves[-1] if len(curves) > 1 else None)
        p = inputs.survival.logrank_p
        add(
            "survival",
            "Überleben neuen Codes (Median Tage)",
            before.median_days if before else None,
            after.median_days if after else None,
            False,
            (f"Log-Rank p = {p:.3f}; " if p is not None else "")
            + (
                f"kurzlebig (≤ 14 Tage) {inputs.survival.short_lived_share_14d:.0%}."
                if inputs.survival.short_lived_share_14d is not None
                else "Kaplan-Meier je Kohorte."
            ),
        )
    top_b, pct_b = _top_files(inputs.hotspots_base, cfg.hotspot_top_share)
    top_h, pct_h = _top_files(inputs.hotspots_head, cfg.hotspot_top_share)
    if inputs.hotspots_head is not None:
        rising = sorted(
            f
            for f in pct_h
            if (f in top_h and f not in top_b) or (pct_h[f] - pct_b.get(f, 0.0) > cfg.hotspot_rank_jump)
        )
        add(
            "new_hotspots",
            "Neu entstehende Hotspots",
            None,  # a count of *new* hotspots has no "before" value
            float(len(rising)),
            True,
            ("Aufgestiegen: " + ", ".join(f.removeprefix("file:") for f in rising[:5]))
            if rising
            else "Keine.",
        )
    return EraIndicators(window_before=win_a, window_after=win_b, signals=tuple(signals))
