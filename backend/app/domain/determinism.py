"""Time and randomness under determinism (Abschnitt 9.1/9.3)."""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

ANALYSIS_SEED = 42


@dataclass(frozen=True)
class HeadClock:
    """``now()`` is the committer date of the analyzed HEAD commit, never the wall clock.
    In system analyses it is the newest HEAD date of the participating repositories."""

    head_date: datetime

    def __post_init__(self) -> None:
        if self.head_date.tzinfo is None:
            raise ValueError("HeadClock requires a timezone-aware datetime")

    def now(self) -> datetime:
        return self.head_date

    def days_ago(self, days: int) -> datetime:
        return self.head_date - timedelta(days=days)


def step_seed(step_id: str, analysis_seed: int = ANALYSIS_SEED) -> int:
    """``int(sha256(f"{analysis_seed}:{step_id}").hexdigest()[:8], 16)``."""
    return int(hashlib.sha256(f"{analysis_seed}:{step_id}".encode()).hexdigest()[:8], 16)


def hash_rank(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_sample(items: Iterable[str], n: int) -> tuple[str, ...]:
    """Deterministic sample of ``n`` items by hash order (no RNG), returned sorted."""
    if n < 0:
        raise ValueError("n must be >= 0")
    unique = sorted(set(items), key=lambda item: (hash_rank(item), item))
    return tuple(sorted(unique[:n]))


def hash_bucket(value: str, k: int) -> int:
    """``sha256(value) mod k``."""
    if k <= 0:
        raise ValueError("k must be > 0")
    return int(hash_rank(value), 16) % k
