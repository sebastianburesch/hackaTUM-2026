"""BE-26 configuration: thresholds from ``rules/grading/comparison.yaml`` (owned by BE-26), the relative noise band
from ``rules/grading/noise.yaml`` and the AI signatures from ``rules/filters/ai_markers.yaml``.

``app.comparison`` may import only domain, contracts and ports, so the files are read directly (same location the
backend settings use: ``RULES_DIR`` or ``backend/rules``). Missing files fall back to the documented defaults.
"""

import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

import yaml

DEFAULT_RULES_DIR = Path(__file__).resolve().parents[2] / "rules"


def rules_dir() -> Path:
    return Path(os.environ.get("RULES_DIR") or DEFAULT_RULES_DIR)


@dataclass(frozen=True)
class AiMarkers:
    trailers: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = ()
    """(lower-case trailer key, value patterns)."""
    message_patterns: tuple[re.Pattern[str], ...] = ()

    def matches(self, subject: str, trailers: list[tuple[str, str]]) -> str | None:
        """The matched signature (pattern) or ``None``."""
        for key, value in trailers:
            for marker_key, patterns in self.trailers:
                if key.lower() != marker_key:
                    continue
                for pattern in patterns:
                    if pattern.search(value):
                        return f"{key}: {pattern.pattern}"
        for pattern in self.message_patterns:
            if pattern.search(subject):
                return pattern.pattern
        return None


@dataclass(frozen=True)
class CompareConfig:
    relative_noise: float = 0.03
    growth_min_head_sites: int = 8
    growth_min_added_sites: int = 5
    growth_min_relative: float = 0.25
    structural_change_distance: float = 0.1
    significance_alpha: float = 0.05
    bootstrap_resamples: int = 2000
    window_days: int = 365
    hotspot_top_share: float = 0.1
    hotspot_rank_jump: float = 0.25
    ai_cutoff: datetime = datetime(2025, 3, 1, tzinfo=UTC)
    markers: AiMarkers = field(default_factory=AiMarkers)


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _thresholds(path: Path) -> dict[str, Any]:
    raw = _load(path).get("thresholds") or {}
    return {k: v.get("value") if isinstance(v, dict) else v for k, v in raw.items()}


def load_markers(path: Path) -> AiMarkers:
    data = _load(path)
    trailers = tuple(
        (str(entry.get("key", "")).lower(), tuple(re.compile(p) for p in entry.get("value_patterns") or ()))
        for entry in data.get("trailers") or ()
    )
    return AiMarkers(trailers, tuple(re.compile(p) for p in data.get("message_patterns") or ()))


@cache
def load_config(root: Path | None = None) -> CompareConfig:
    base = root or rules_dir()
    t = _thresholds(base / "grading" / "comparison.yaml")
    noise = _thresholds(base / "grading" / "noise.yaml")
    d = CompareConfig()
    cutoff = t.get("ai_cutoff")
    return CompareConfig(
        relative_noise=float(noise.get("relative_noise", d.relative_noise)),
        growth_min_head_sites=int(t.get("growth_min_head_sites", d.growth_min_head_sites)),
        growth_min_added_sites=int(t.get("growth_min_added_sites", d.growth_min_added_sites)),
        growth_min_relative=float(t.get("growth_min_relative", d.growth_min_relative)),
        structural_change_distance=float(t.get("structural_change_distance", d.structural_change_distance)),
        significance_alpha=float(t.get("significance_alpha", d.significance_alpha)),
        bootstrap_resamples=int(t.get("bootstrap_resamples", d.bootstrap_resamples)),
        window_days=int(t.get("window_days", d.window_days)),
        hotspot_top_share=float(t.get("hotspot_top_share", d.hotspot_top_share)),
        hotspot_rank_jump=float(t.get("hotspot_rank_jump", d.hotspot_rank_jump)),
        ai_cutoff=datetime.fromisoformat(str(cutoff)).replace(tzinfo=UTC) if cutoff else d.ai_cutoff,
        markers=load_markers(base / "filters" / "ai_markers.yaml"),
    )
