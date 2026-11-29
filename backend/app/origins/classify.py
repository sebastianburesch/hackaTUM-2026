"""How the origin of a finding is traced, per producing step (CCR-0141, table in docs/modules/be-14.md).

Every step that provides ``findings/*`` must be listed here; ``tests/unit/origins`` checks this against
``STEP_SPECS`` so a new producer cannot silently fall through.
"""

from typing import Literal

Kind = Literal["snapshot", "head_line", "head_threshold", "history", "tool"]

_LINT = ("ruff", "pmd", "checkstyle", "biome", "shellcheck", "hadolint", "editorconfig")

STEP_KINDS: dict[str, Kind] = {
    # snapshot scope: window from the stored snapshot findings, then blame inside it
    **dict.fromkeys(
        (
            "analyze.architecture_conformance",
            "analyze.module_api",
            "analyze.cycles",
            "analyze.coupling",
            "analyze.erosion",
            "analyze.duplication",
            *(f"analyze.lint.{tool}" for tool in _LINT),
            "analyze.curated_rules",
            "analyze.coding_standard",
            "analyze.style_consistency",
            "analyze.tests",
            "analyze.contracts",
        ),
        "snapshot",
    ),
    # HEAD scope, the finding sits on concrete lines
    **dict.fromkeys(
        (
            "analyze.security.sast",
            "analyze.security.config",
            "analyze.dead_code",
            "analyze.entity_leak",
            "analyze.security.deps",
            "analyze.outdated",
            "analyze.licenses",
        ),
        "head_line",
    ),
    # HEAD scope, threshold rules: blame names the commit that last grew the code
    **dict.fromkeys(
        ("analyze.complexity_findings", "analyze.god_class", "analyze.cohesion", "analyze.concerns"),
        "head_threshold",
    ),
    # findings that describe the history itself have no birth commit
    **dict.fromkeys(
        (
            "analyze.hotspots",
            "analyze.change_coupling",
            "analyze.blast_radius",
            "analyze.ownership",
            "analyze.conway",
            "analyze.system",
            "analyze.change_amplification",
            "analyze.szz",
            "analyze.rework",
            "analyze.many_cooks",
        ),
        "history",
    ),
    # the tool reports the first commit itself (``primary_span.commit_sha``)
    "analyze.security.secrets": "tool",
}


def kind_of(step_id: str) -> Kind | None:
    return STEP_KINDS.get(step_id)
