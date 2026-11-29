"""Text blocks of BE-24 (Abschnitt 26: verdict, dimension reasons, executive summary).

Jinja2 with ``StrictUndefined`` (``app.pipeline.rules.template_environment``). The blocks live in the step package
rather than ``rules/templates/explain/`` because steps have no template loader and the step cache key does not
include the rules version – a text change here bumps the step version instead.
"""

from typing import Any

from app.domain.models.common import Dimension
from app.pipeline.rules import template_environment

DIMENSION_LABELS: dict[Dimension, str] = {
    Dimension.MODULARITY: "Modularity",
    Dimension.ANALYSABILITY: "Analysability",
    Dimension.MODIFIABILITY: "Modifiability",
    Dimension.TESTABILITY: "Testability",
    Dimension.SECURITY: "Security",
    Dimension.KNOWLEDGE: "Knowledge distribution",
}

BLOCKS: dict[str, str] = {
    "verdict": (
        "Overall score {{ score }} of 100"
        "{% if weakest %}; the weakest area is {{ weakest }}{% else %}; no area could be rated{% endif %}"
        "{% if top %}, tackle first: {{ top }}{% endif %}."
    ),
    "dimension": (
        "{% if score is not none %}{{ name }}: {{ score }} of 100{% if metric %}, driven by {{ metric }}"
        "{% if value is not none %} ({{ value }}){% endif %}{% endif %}.{% else %}{{ name }} is not rated"
        "{% if missing %} – missing {{ missing }}{% endif %}.{% endif %}"
        "{% if confidence < 1 and score is not none %} Confidence {{ confidence | pct(0) }}.{% endif %}"
    ),
    "summary_scores": (
        "{% if weakest %}The overall score is {{ score }} of 100; {{ weakest }} is the weakest area ({{ weakest_score }})"
        "{% if strongest %} and {{ strongest }} the strongest ({{ strongest_score }}){% endif %}."
        "{% else %}The overall score is {{ score }} of 100.{% endif %}"
    ),
    "summary_first": "Most urgent: {{ title }}.",
    "summary_none": "There is no finding that needs immediate attention.",
    "drift": "Since the cutoff, {{ bad }} metrics got worse and {{ good }} improved.",
    "top_title": "Tackle first",
    "drift_title": "History",
    "verdict_title": "Verdict",
    "not_iso": "additional, not part of ISO/IEC 25010",
}

_ENV = template_environment()


def text(block: str, **variables: Any) -> str:
    return _ENV.from_string(BLOCKS[block]).render(**variables).strip()


def dimension_label(dimension: Dimension) -> str:
    return DIMENSION_LABELS[dimension]


def join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def fmt_value(value: float | None, unit: str | None) -> str | None:
    if value is None:
        return None
    if unit == "ratio":
        return f"{value * 100:.0f}%"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def fmt_score(value: float | None) -> int | None:
    """Score on the 1–100 scale as shown in the UI (rounded half up, never below 1)."""
    if value is None:
        return None
    return max(1, min(100, int(value + 0.5)))


__all__ = ["dimension_label", "fmt_score", "fmt_value", "join", "text"]
