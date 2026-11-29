"""Verdict reasoning from the text block ``rules/templates/comparison/en/verdict.j2`` (Jinja2, sandboxed,
``StrictUndefined``): top-3 waterfall contributions and the drift class."""

from functools import cache
from typing import Any

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

from app.comparison.config import rules_dir

DIMENSION_LABELS = {
    "modularity": "Modularity",
    "analysability": "Analysability",
    "modifiability": "Modifiability",
    "testability": "Testability",
    "security": "Security",
    "knowledge": "Knowledge distribution",
}
DRIFT_LABELS = {
    "refactoring": "refactoring",
    "erosion": "erosion",
    "restructuring": "restructuring",
    "stable": "stable",
}


def _num(value: float, digits: int = 0) -> str:
    return f"{value:,.{digits}f}"


def _pct(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f}%"


def _signed(value: float, digits: int = 1) -> str:
    return ("+" if value > 0 else "") + _num(value, digits)


@cache
def _template() -> Any:
    env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
    env.filters["num"] = _num
    env.filters["pct"] = _pct
    env.filters["signed"] = _signed
    path = rules_dir() / "templates" / "comparison" / "en" / "verdict.j2"
    return env.from_string(path.read_text(encoding="utf-8").strip())


def reasoning(**values: Any) -> str:
    return str(_template().render(**values))
