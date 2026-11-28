"""Stable, human-readable entity IDs and derived hashes (Abschnitt 11.1).

Every module builds IDs through these helpers so that the same thing gets the same ID everywhere.
"""

import hashlib
import re

_ENTITY_PREFIXES = (
    "repo",
    "subsystem",
    "module",
    "dir",
    "file",
    "sym",
    "endpoint",
    "topic",
    "dep",
    "author",
)
ENTITY_ID_RE = re.compile(r"^(repo|subsystem|module|dir|file|sym|endpoint|topic|dep|author)(:.*)?$")


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def repo_id(key: str = "") -> str:
    """``repo:`` in a repo analysis, ``repo:<key>`` in a system analysis."""
    return f"repo:{key}"


def subsystem_id(name: str) -> str:
    return f"subsystem:{name}"


def module_id(name: str, repo_key: str = "") -> str:
    """Module names carry the prefix ``<key>:`` in system analyses."""
    return f"module:{repo_key}:{name}" if repo_key else f"module:{name}"


def dir_id(path: str) -> str:
    return f"dir:{path}"


def file_id(path: str) -> str:
    return f"file:{path}"


def symbol_id(language: str, qualified_name: str) -> str:
    return f"sym:{language}:{qualified_name}"


def endpoint_id(method: str, normalized_route: str) -> str:
    return f"endpoint:{method.upper()}:{normalized_route}"


def topic_id(normalized_name: str) -> str:
    return f"topic:{normalized_name}"


def dependency_id(ecosystem: str, name: str) -> str:
    return f"dep:{ecosystem}:{name}"


def normalize_email(email: str) -> str:
    """Lowercase; GitHub noreply ``12345+user@users.noreply.github.com`` maps to ``user`` (BE-01)."""
    value = email.strip().lower()
    match = re.fullmatch(r"(?:\d+\+)?([^@]+)@users\.noreply\.github\.com", value)
    return match.group(1) if match else value


def author_id(email: str) -> str:
    """Pseudonymous author ID. E-mail addresses never appear in the UI or the report (Abschnitt 2.5)."""
    return f"author:{sha256_hex(normalize_email(email))[:12]}"


def edge_id(kind: str, source: str, target: str) -> str:
    """``sha256(kind|source|target)[:12]`` (Abschnitt 11.2)."""
    return sha256_hex(f"{kind}|{source}|{target}")[:12]


def fact_id(metric_id: str, entity_id: str) -> str:
    """``sha256(metric_id|entity_id)[:12]`` (Abschnitt 11.2)."""
    return sha256_hex(f"{metric_id}|{entity_id}")[:12]


def entity_kind_prefix(entity_id: str) -> str:
    return entity_id.split(":", 1)[0]


def path_of(entity_id: str) -> str | None:
    """Path for ``file:`` and ``dir:`` IDs, else ``None``."""
    prefix, _, rest = entity_id.partition(":")
    return rest if prefix in ("file", "dir") and rest else None


def is_entity_id(value: str) -> bool:
    return bool(ENTITY_ID_RE.match(value))
