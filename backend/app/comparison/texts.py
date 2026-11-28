"""Verdict reasoning from the text block ``rules/templates/comparison/<locale>/verdict.j2`` (Jinja2, sandboxed,
``StrictUndefined``): top-3 waterfall contributions and the drift class. An LLM paraphrase (BE-23) is optional and
never changes the numbers."""

from functools import cache
from typing import Any

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

from app.comparison.config import rules_dir

DIMENSION_LABELS = {
    "de": {
        "modularity": "Modularität",
        "analysability": "Analysierbarkeit",
        "modifiability": "Änderbarkeit",
        "testability": "Testbarkeit",
        "security": "Sicherheit",
        "knowledge": "Wissensverteilung",
    },
    "en": {
        "modularity": "Modularity",
        "analysability": "Analysability",
        "modifiability": "Modifiability",
        "testability": "Testability",
        "security": "Security",
        "knowledge": "Knowledge distribution",
    },
}
DRIFT_LABELS = {
    "de": {"refactoring": "Refactoring", "erosion": "Erosion", "restructuring": "Umbau", "stable": "stabil"},
    "en": {
        "refactoring": "refactoring",
        "erosion": "erosion",
        "restructuring": "restructuring",
        "stable": "stable",
    },
}


def _num(value: float, digits: int = 0) -> str:
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def _pct(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f} %".replace(".", ",")


def _signed(value: float, digits: int = 2) -> str:
    return ("+" if value > 0 else "") + _num(value, digits)


@cache
def _template(locale: str) -> Any:
    env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
    env.filters["num"] = _num
    env.filters["pct"] = _pct
    env.filters["signed"] = _signed
    path = rules_dir() / "templates" / "comparison" / locale / "verdict.j2"
    return env.from_string(path.read_text(encoding="utf-8").strip())


def reasoning(locale: str, **values: Any) -> str:
    loc = locale if locale in DIMENSION_LABELS else "de"
    return str(_template(loc).render(**values))
