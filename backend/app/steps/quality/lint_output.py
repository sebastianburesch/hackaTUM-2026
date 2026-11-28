"""Normalisation of linter output (SARIF 2.1.0, ShellCheck ``json1``, Code Climate JSON) into ``RawIssue``.

Parsing is strictly separated from the invocation (Abschnitt 12.2). Paths in tool output are absolute
(``file:///…``) or relative; they are mapped back to repository paths by suffix matching against the inventory,
so recorded outputs stay valid regardless of the checkout location."""

import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any
from urllib.parse import unquote

import yaml

from app.domain.models.common import Severity
from app.steps.quality._common import LINT_RULES


@dataclass(frozen=True, order=True)
class RawIssue:
    path: str
    line: int
    end_line: int
    rule: str
    level: str
    """Tool level as reported (``error``, ``warning``, ``note``, ``info``, ``style``, ``minor``…)."""
    message: str


class PathResolver:
    """Map a tool path/URI to a repository path (or ``None`` if the file is not one we report on)."""

    def __init__(self, paths: Iterable[str]) -> None:
        self._paths = frozenset(paths)

    def __call__(self, raw: str) -> str | None:
        value = unquote(raw.strip())
        value = re.sub(r"^file:(//)?", "", value)
        value = value.replace("\\", "/")
        while value.startswith("./"):
            value = value[2:]
        if value in self._paths:
            return value
        parts = [p for p in value.split("/") if p]
        for index in range(len(parts)):
            candidate = "/".join(parts[index:])
            if candidate in self._paths:
                return candidate
        return None


def _int(value: Any, default: int) -> int:
    return value if isinstance(value, int) and value >= 1 else default


def parse_sarif(data: bytes, resolve: Callable[[str], str | None]) -> list[RawIssue]:
    """SARIF 2.1.0 (``sarif``): ``ruleId`` (or ``rule.id``), ``level`` (default: the rule's
    ``defaultConfiguration.level``, else ``warning``), first physical location."""
    if not data.strip():
        return []
    document = json.loads(data)
    issues: list[RawIssue] = []
    for run in document.get("runs", ()):
        driver = (run.get("tool") or {}).get("driver") or {}
        rules = driver.get("rules") or []
        default_levels = {
            str(r.get("id")): ((r.get("defaultConfiguration") or {}).get("level") or "warning") for r in rules
        }
        for result in run.get("results", ()):
            rule = result.get("ruleId") or (result.get("rule") or {}).get("id")
            if rule is None and isinstance(result.get("ruleIndex"), int) and result["ruleIndex"] < len(rules):
                rule = rules[result["ruleIndex"]].get("id")
            if not rule:
                continue
            level = result.get("level") or default_levels.get(str(rule), "warning")
            message = ((result.get("message") or {}).get("text") or "").strip()
            for location in result.get("locations", ())[:1]:
                physical = location.get("physicalLocation") or {}
                uri = (physical.get("artifactLocation") or {}).get("uri")
                path = resolve(uri) if isinstance(uri, str) else None
                if path is None:
                    continue
                region = physical.get("region") or {}
                start = _int(region.get("startLine"), 1)
                issues.append(
                    RawIssue(
                        path, start, max(start, _int(region.get("endLine"), start)), str(rule), level, message
                    )
                )
    return issues


def parse_shellcheck(data: bytes, resolve: Callable[[str], str | None]) -> list[RawIssue]:
    """ShellCheck ``-f json1``: ``{"comments": [{file, line, endLine, level, code, message}]}``."""
    if not data.strip():
        return []
    issues = []
    for item in json.loads(data).get("comments", ()):
        path = resolve(str(item.get("file", "")))
        if path is None:
            continue
        start = _int(item.get("line"), 1)
        issues.append(
            RawIssue(
                path,
                start,
                max(start, _int(item.get("endLine"), start)),
                f"SC{item.get('code')}",
                str(item.get("level", "warning")),
                str(item.get("message", "")).strip(),
            )
        )
    return issues


def _slug(description: str) -> str:
    base = re.sub(r"\(.*?\)|:.*$", "", description.lower())
    return re.sub(r"[^a-z0-9]+", "-", base).strip("-") or "editorconfig"


def parse_codeclimate(data: bytes, resolve: Callable[[str], str | None]) -> list[RawIssue]:
    """Code Climate JSON (editorconfig-checker ``-f codeclimate``). The rule is the slug of the description
    without details in parentheses (``wrong indent style found (tabs instead of spaces)`` →
    ``wrong-indent-style-found``)."""
    if not data.strip():
        return []
    issues = []
    for item in json.loads(data):
        location = item.get("location") or {}
        path = resolve(str(location.get("path", "")))
        if path is None:
            continue
        lines = location.get("lines") or {}
        start = _int(lines.get("begin"), 1)
        description = str(item.get("description", "")).strip()
        issues.append(
            RawIssue(
                path,
                start,
                max(start, _int(lines.get("end"), start)),
                _slug(description),
                str(item.get("severity", "minor")),
                description,
            )
        )
    return issues


def short_rule(tool: str, rule: str) -> str:
    """Readable rule IDs: Checkstyle ``com.puppycrawl…UnusedImportsCheck`` → ``UnusedImports``; Biome
    ``lint/suspicious/noDebugger`` → ``suspicious/noDebugger``."""
    if tool == "checkstyle":
        return rule.rsplit(".", 1)[-1].removesuffix("Check")
    if tool == "biome":
        return rule.removeprefix("lint/")
    return rule


@dataclass(frozen=True)
class SeverityMap:
    levels: Mapping[str, Severity]
    tools: Mapping[str, Mapping[str, Severity]]
    rules: Mapping[str, Mapping[str, Severity]]

    def severity(self, tool: str, rule: str, level: str) -> Severity:
        for prefix_rule, severity in sorted(self.rules.get(tool, {}).items(), key=lambda kv: -len(kv[0])):
            if rule == prefix_rule or (prefix_rule.endswith("*") and rule.startswith(prefix_rule[:-1])):
                return severity
        level = level.lower()
        return self.tools.get(tool, {}).get(level) or self.levels.get(level, Severity.LOW)


@cache
def severity_map() -> SeverityMap:
    """``rules/lint/severity.yaml``: tool level → severity, per-tool level overrides and rule overrides."""
    raw = yaml.safe_load((LINT_RULES / "severity.yaml").read_text(encoding="utf-8")) or {}

    def conv(items: Mapping[str, str] | None) -> dict[str, Severity]:
        return {str(k): Severity(v) for k, v in (items or {}).items()}

    return SeverityMap(
        levels=conv(raw.get("levels")),
        tools={t: conv(v) for t, v in (raw.get("tools") or {}).items()},
        rules={t: conv(v) for t, v in (raw.get("rules") or {}).items()},
    )
