"""Knowledge metrics (Abschnitt 15, BE-15/BE-22): Degree of Authorship (Fritz et al. 2014, as used by
Avelino et al. 2016) and the greedy truck factor.

Coefficients and thresholds are the published values [VERIFIZIEREN in BE-15 against Avelino et al. 2016]."""

import math
from collections.abc import Mapping
from dataclasses import dataclass

DOA_INTERCEPT = 3.293
DOA_FA = 1.098
DOA_DL = 0.164
DOA_AC = 0.321
AUTHOR_NORMALIZED_THRESHOLD = 0.75
AUTHOR_ABSOLUTE_THRESHOLD = 3.293


def degree_of_authorship(first_authorship: bool, deliveries: int, acceptances: int) -> float:
    """``DOA = 3.293 + 1.098·FA + 0.164·DL − 0.321·ln(1 + AC)``."""
    if deliveries < 0 or acceptances < 0:
        raise ValueError("deliveries and acceptances must be >= 0")
    return (
        DOA_INTERCEPT
        + DOA_FA * (1 if first_authorship else 0)
        + DOA_DL * deliveries
        - DOA_AC * math.log1p(acceptances)
    )


def doa_authors(
    doas: Mapping[str, float],
    normalized_threshold: float = AUTHOR_NORMALIZED_THRESHOLD,
    absolute_threshold: float = AUTHOR_ABSOLUTE_THRESHOLD,
) -> tuple[str, ...]:
    """Authors of a file: normalized DOA (DOA / max DOA) > threshold and absolute DOA ≥ threshold."""
    if not doas:
        return ()
    top = max(doas.values())
    if top <= 0:
        return ()
    return tuple(
        sorted(a for a, d in doas.items() if d / top > normalized_threshold and d >= absolute_threshold)
    )


@dataclass(frozen=True)
class TruckFactor:
    value: int
    removed: tuple[str, ...]
    """Authors removed in order until more than ``coverage`` of the files were orphaned."""
    orphaned_share: float


def truck_factor(file_authors: Mapping[str, frozenset[str] | set[str]], coverage: float = 0.5) -> TruckFactor:
    """Greedy truck factor: repeatedly remove the author of most files (ties by ID) until > ``coverage`` of the
    files have no author left. Files without authors count as orphaned from the start."""
    if not 0 < coverage < 1:
        raise ValueError("coverage must be in (0, 1)")
    total = len(file_authors)
    if total == 0:
        return TruckFactor(0, (), 0.0)
    remaining = {f: set(a) for f, a in file_authors.items()}
    removed: list[str] = []

    def orphaned() -> int:
        return sum(1 for authors in remaining.values() if not authors)

    while orphaned() / total <= coverage:
        counts: dict[str, int] = {}
        for authors in remaining.values():
            for author in authors:
                counts[author] = counts.get(author, 0) + 1
        if not counts:
            break
        author = min(counts, key=lambda a: (-counts[a], a))
        removed.append(author)
        for authors in remaining.values():
            authors.discard(author)
    return TruckFactor(len(removed), tuple(removed), orphaned() / total)
