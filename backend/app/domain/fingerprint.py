"""Finding fingerprints, stable across code moves (Abschnitt 11.3).

``fingerprint = sha256("v1|" + rule_id + "|" + anchor)[:16]``. Modules never rebuild this; they pass
anchors to ``FindingBuilder`` (``app/pipeline/findings.py``), which calls these functions.
"""

import hashlib
import re
from collections.abc import Iterable

FINGERPRINT_VERSION = "v1"

_WS = re.compile(r"\s+")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fingerprint(rule_id: str, anchor: str) -> str:
    if not rule_id or not anchor:
        raise ValueError("rule_id and anchor must be non-empty")
    return _sha(f"{FINGERPRINT_VERSION}|{rule_id}|{anchor}")[:16]


def structural_anchor(entity_ids: Iterable[str]) -> str:
    """Cycle, violation, god class, cohesion, hotspot, coupling: sorted, ``,``-joined entity IDs."""
    ids = sorted(set(entity_ids))
    if not ids:
        raise ValueError("structural anchor needs at least one entity id")
    return ",".join(ids)


def normalize_code_line(line: str, line_comment_prefixes: tuple[str, ...] = ("//", "#")) -> str:
    """Collapse whitespace and remove comments on the line.

    Heuristic by design: a comment marker inside a string literal is treated as a comment as well. This only
    affects the stability of the anchor, never correctness, because the anchor also includes the enclosing
    symbol and the occurrence index.
    """
    text = _BLOCK_COMMENT.sub(" ", line)
    for prefix in line_comment_prefixes:
        index = text.find(prefix)
        if index != -1:
            text = text[:index]
    return _WS.sub(" ", text).strip()


def code_anchor(enclosing_symbol_id: str, normalized_line: str, occurrence_index: int) -> str:
    """Lint, SAST, function complexity, curated rule."""
    if occurrence_index < 0:
        raise ValueError("occurrence_index must be >= 0")
    return f"{enclosing_symbol_id}|{_sha(normalized_line)}|{occurrence_index}"


def grouped_anchor(rule_key: str, module_id: str) -> str:
    """Grouped findings (rule × module)."""
    return f"{rule_key}|{module_id}"


def dependency_anchor(ecosystem: str, name: str, advisory_id: str) -> str:
    """CVE in a dependency: ``dep:<eco>:<name>|<OSV-ID>``."""
    return f"dep:{ecosystem}:{name}|{advisory_id}"


def secret_anchor(gitleaks_rule_id: str, first_commit_sha: str, path: str) -> str:
    return f"{gitleaks_rule_id}|{first_commit_sha}|{path}"


def contract_anchor(method: str, normalized_route: str, caller_path: str | None = None) -> str:
    """``endpoint:`` or call anchor (method, normalized route, file of the caller)."""
    base = f"endpoint:{method.upper()}:{normalized_route}"
    return f"{base}|{caller_path}" if caller_path else base
