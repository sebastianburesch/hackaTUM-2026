"""Erosion objects: which findings count as erosion and which nodes describe them."""

from collections.abc import Iterable

from app.domain.models.findings import Finding
from app.domain.models.forensics import ErosionKind

MAX_OBJECTS = 15

RULES: dict[str, tuple[str, ErosionKind]] = {
    "ARCH-001": ("analyze.cycles", "module_cycle"),
    "ARCH-002": ("analyze.cycles", "file_cycle"),
    "ARCH-003": ("analyze.architecture_conformance", "layer_violation"),
    "ARCH-007": ("analyze.module_api", "api_bypass"),
}
"""rule → (producing step, kind). Every step must be snapshot-scope (checked by a unit test)."""


def kind_of(rule_id: str) -> ErosionKind | None:
    entry = RULES.get(rule_id)
    return entry[1] if entry else None


def nodes_of(finding: Finding, kind: ErosionKind) -> tuple[str, ...]:
    """Cycle members (modules or files); for violations the entities of the finding."""
    prefix = {"module_cycle": "module:", "file_cycle": "file:"}.get(kind)
    ids = [e for e in finding.entity_ids if prefix is None or e.startswith(prefix)]
    return tuple(sorted(ids or finding.entity_ids))


def select(findings: Iterable[Finding]) -> tuple[list[Finding], int]:
    """Top ``MAX_OBJECTS`` by priority, then fingerprint; the number of the rest."""
    ordered = sorted(findings, key=lambda f: (-f.priority, f.fingerprint))
    return ordered[:MAX_OBJECTS], max(0, len(ordered) - MAX_OBJECTS)
