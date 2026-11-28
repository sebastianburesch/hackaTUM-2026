"""Loading the rule catalog from ``backend/rules`` (Abschnitt 13.6) and the path filters."""

import fnmatch
import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jinja2 import StrictUndefined, TemplateSyntaxError
from jinja2.sandbox import SandboxedEnvironment

from app.domain.models.metrics import MetricDef
from app.domain.models.rules import GradingFile, LiteratureEntry, RuleCatalog, RuleDef


class RuleCatalogError(ValueError):
    pass


def template_environment() -> SandboxedEnvironment:
    """Jinja2 for text blocks: sandboxed, ``StrictUndefined`` (missing variables are errors), no autoescape
    (plain text). Filters for German number formatting."""
    env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False, keep_trailing_newline=False)
    env.filters["pct"] = _pct
    env.filters["num"] = _num
    env.filters["join_names"] = _join_names
    return env


def _pct(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f} %".replace(".", ",")


def _num(value: float, digits: int = 0) -> str:
    text = f"{value:,.{digits}f}"
    return text.replace(",", " ").replace(".", ",")


def _join_names(values: Iterable[object], sep: str = ", ", last: str = " und ") -> str:
    items = [str(getattr(v, "name", v)) for v in values]
    if len(items) <= 1:
        return "".join(items)
    return sep.join(items[:-1]) + last + items[-1]


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RuleCatalogError(f"{path}: invalid YAML: {exc}") from exc


def rules_version(rules_dir: Path) -> str:
    """sha256 over all files of ``rules/`` (relative path + content with normalized newlines)."""
    digest = hashlib.sha256()
    for path in sorted(p for p in rules_dir.rglob("*") if p.is_file()):
        rel = path.relative_to(rules_dir).as_posix()
        if rel.startswith(".") or "/." in rel:
            continue
        digest.update(rel.encode())
        digest.update(b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
        digest.update(b"\0")
    return digest.hexdigest()


def load_rule_catalog(rules_dir: Path) -> RuleCatalog:
    rules: dict[str, RuleDef] = {}
    metrics: dict[str, MetricDef] = {}
    grading: dict[str, GradingFile] = {}
    literature: dict[str, LiteratureEntry] = {}
    errors: list[str] = []

    for path in sorted((rules_dir / "catalog").glob("*.yaml")):
        for raw in _read_yaml(path) or []:
            rule = RuleDef.model_validate(raw)
            if rule.id in rules:
                errors.append(f"duplicate rule id {rule.id} ({path.name})")
            rules[rule.id] = rule
    for path in sorted((rules_dir / "metrics").glob("*.yaml")):
        for raw in _read_yaml(path) or []:
            metric = MetricDef.model_validate(raw)
            if metric.id in metrics:
                errors.append(f"duplicate metric id {metric.id} ({path.name})")
            metrics[metric.id] = metric
    for path in sorted((rules_dir / "grading").glob("*.yaml")):
        content = _read_yaml(path) or {}
        grading[path.name] = GradingFile.model_validate(content)
    literature_files = [rules_dir / "literature.yaml", *sorted((rules_dir / "literature.d").glob("*.yaml"))]
    for path in literature_files:
        if not path.exists():
            continue
        for raw in _read_yaml(path) or []:
            entry = LiteratureEntry.model_validate(raw)
            if entry.id in literature:
                errors.append(f"duplicate literature id {entry.id} ({path.name})")
            literature[entry.id] = entry

    env = template_environment()
    for rule in rules.values():
        templates = [rule.title_template, rule.summary_template] + ([rule.fix.template] if rule.fix else [])
        for template in templates:
            try:
                env.parse(template)
            except TemplateSyntaxError as exc:
                errors.append(f"{rule.id}: template syntax error: {exc}")
        for severity_rule in rule.severity_rules:
            try:
                env.compile_expression(severity_rule.when)
            except TemplateSyntaxError as exc:
                errors.append(f"{rule.id}: invalid severity rule {severity_rule.when!r}: {exc}")
    for metric in metrics.values():
        if metric.fact_template:
            try:
                env.parse(metric.fact_template)
            except TemplateSyntaxError as exc:
                errors.append(f"metric {metric.id}: template syntax error: {exc}")

    if errors:
        raise RuleCatalogError("; ".join(sorted(errors)))
    return RuleCatalog(
        rules=dict(sorted(rules.items())),
        metrics=dict(sorted(metrics.items())),
        grading=dict(sorted(grading.items())),
        literature=dict(sorted(literature.items())),
        version=rules_version(rules_dir),
    )


@dataclass(frozen=True)
class PathPatterns:
    """Glob patterns from ``rules/filters/<name>.yaml`` (``patterns: [...]``), matched on POSIX paths.
    ``dir/`` patterns match any path segment named ``dir``."""

    name: str
    patterns: tuple[str, ...]

    def matches(self, path: str) -> bool:
        segments = path.split("/")
        for pattern in self.patterns:
            if pattern.endswith("/"):
                if pattern[:-1] in segments[:-1]:
                    return True
            elif fnmatch.fnmatchcase(path, pattern) or fnmatch.fnmatchcase(segments[-1], pattern):
                return True
        return False


@dataclass(frozen=True)
class NonProductionFilter:
    """``rules/filters/non_production.yaml`` (owned by BE-01): tooling/example/test paths."""

    tooling: PathPatterns
    example: PathPatterns
    test: PathPatterns

    def is_non_production(self, path: str) -> bool:
        return self.tooling.matches(path) or self.example.matches(path) or self.test.matches(path)


def load_non_production_filter(rules_dir: Path) -> NonProductionFilter:
    raw = _read_yaml(rules_dir / "filters" / "non_production.yaml") or {}
    return NonProductionFilter(
        tooling=PathPatterns("tooling", tuple(raw.get("tooling", ()))),
        example=PathPatterns("example", tuple(raw.get("example", ()))),
        test=PathPatterns("test", tuple(raw.get("test", ()))),
    )
