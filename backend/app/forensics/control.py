"""Control group: comparable production files outside every erosion, matched per involved file on language, churn
decile (commits in the 12 months before the birth) and size decile. Selection by hash – deterministic, no RNG."""

import hashlib
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from app.domain.models.inventory import FileClass, FileInventory, SourceRole
from app.forensics.cost import HistoryIndex

PER_FILE = 3
MIN_CONTROL_FILES = 10
CHURN_WINDOW = timedelta(days=365)


def _deciles(values: dict[str, int]) -> dict[str, int]:
    ordered = sorted(values, key=lambda p: (values[p], p))
    n = len(ordered)
    return {p: min(9, i * 10 // n) for i, p in enumerate(ordered)} if n else {}


def control_sides(
    fingerprint: str,
    sides: Sequence[Sequence[str]],
    excluded: Iterable[str],
    inventory: FileInventory | None,
    index: HistoryIndex,
    birth: datetime,
) -> tuple[tuple[str, ...], ...] | None:
    """Control files grouped like the sides of their partner files; ``None`` below ``MIN_CONTROL_FILES``."""
    if inventory is None:
        return None
    language = {f.path: f.language for f in inventory.files}
    involved = {p for paths in sides for p in paths}
    blocked = involved | set(excluded)
    candidates = [
        f.path
        for f in inventory.files
        if f.file_class is FileClass.SOURCE
        and f.role in (None, SourceRole.PRODUCTION)
        and f.path not in blocked
        and f.path in index.first_seen
        and index.first_seen[f.path] <= birth
    ]
    pool = set(candidates) | involved
    churn = dict.fromkeys(pool, 0)
    for commit, touched in index.touches:
        if birth - CHURN_WINDOW <= commit.committer_date < birth:
            for path in touched & pool:
                churn[path] += 1
    churn_dec = _deciles(churn)
    size_dec = _deciles({p: index.lines.get(p, 0) for p in pool})

    used: set[str] = set()
    groups: list[list[str]] = [[] for _ in sides]
    for side, paths in enumerate(sides):
        for path in paths:
            picked: list[str] = []
            for widen in range(3):
                matches = [
                    c
                    for c in candidates
                    if c not in used
                    and language.get(c) == language.get(path)
                    and abs(churn_dec.get(c, 0) - churn_dec.get(path, 0)) <= widen
                    and abs(size_dec.get(c, 0) - size_dec.get(path, 0)) <= widen
                ]
                matches.sort(key=lambda c: hashlib.sha256(f"{fingerprint}|{path}|{c}".encode()).hexdigest())
                for c in matches:
                    if len(picked) == PER_FILE:
                        break
                    picked.append(c)
                    used.add(c)
                if len(picked) == PER_FILE:
                    break
            groups[side].extend(picked)
    if sum(len(g) for g in groups) < MIN_CONTROL_FILES:
        return None
    return tuple(tuple(sorted(g)) for g in groups)
