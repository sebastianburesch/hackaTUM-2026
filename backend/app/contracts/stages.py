"""Pipeline stages and scopes (Abschnitt 12.1). Defined here (not in ``app.pipeline``) so that layers below the
pipeline can use them; ``app.pipeline.stage`` re-exports them."""

from enum import IntEnum, StrEnum


class Stage(IntEnum):
    REPOSITORY = 1
    PARSE = 2
    MODEL = 3
    VISUALIZE = 4
    ANALYZE = 5
    JUDGE = 6
    EXPLAIN = 7


STAGE_NAMES_DE: dict[Stage, str] = {
    Stage.REPOSITORY: "Repository",
    Stage.PARSE: "Parse",
    Stage.MODEL: "Model",
    Stage.VISUALIZE: "Visualize",
    Stage.ANALYZE: "Analyze",
    Stage.JUDGE: "LLM Judge",
    Stage.EXPLAIN: "Explain",
}


class Scope(StrEnum):
    HISTORY = "history"
    """Works on the git history (mirror), no worktree needed, runs once."""
    SNAPSHOT = "snapshot"
    """Runs for every timeline snapshot AND for HEAD (timeline-capable)."""
    HEAD = "head"
    """Runs only for the analyzed commit."""


REPO_ONLY = frozenset({"repo"})
SYSTEM_ONLY = frozenset({"system"})
BOTH = frozenset({"repo", "system"})
"""Values for a step's ``analysis_kinds``."""
