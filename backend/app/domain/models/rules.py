"""Schema of the rule, metric, grading and literature files under ``backend/rules`` (Abschnitt 13.6) and the
pure, validated ``RuleCatalog``. Loading from disk lives in ``app/pipeline/rules.py``."""

import re
from typing import Literal

from pydantic import Field

from app.domain.models.common import Dimension, Model, NonEmptyStr, Severity
from app.domain.models.metrics import MetricDef

RULE_ID_RE = re.compile(r"^[A-Z]{3,4}-\d{3}$")
SOURCE_RE = re.compile(r"^(benchmark:[\w.\-]+|heuristic:[\w.\-]+|[a-z][a-z0-9]*\d{4}[a-z]?|[a-z][a-z0-9_]+)$")
"""A threshold source: literature ID, ``benchmark:<calibration_id>`` or ``heuristic:<adr-id>``."""


class SeverityRule(Model):
    when: NonEmptyStr
    """Jinja2 expression over the finding's template variables, e.g. ``n >= 4``."""
    severity: Severity


class FixTemplate(Model):
    pattern: NonEmptyStr
    template: NonEmptyStr


class RuleExplain(Model):
    one_liner: NonEmptyStr
    why_important: str | None = None


class RuleDef(Model):
    """One entry of ``rules/catalog/<modul>.yaml``."""

    id: str = Field(pattern=RULE_ID_RE.pattern)
    module: NonEmptyStr
    title_template: NonEmptyStr
    summary_template: NonEmptyStr
    dimension: Dimension | Literal["per_rule"]
    """``per_rule`` = the producing step passes the dimension (PAT-001: "laut Regel")."""
    category: NonEmptyStr
    default_severity: Severity
    severity_rules: tuple[SeverityRule, ...] = ()
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    candidate: bool = False
    """Heuristic candidate (UI "Kandidat"), reduced confidence."""
    scope: Literal["repo", "system"] = "repo"
    literature: tuple[str, ...] = ()
    thresholds_ref: str | None = None
    """``grading/<file>.yaml#<threshold_key>``."""
    fix: FixTemplate | None = None
    effort_model: str | None = None
    explain: RuleExplain
    status: Literal["draft", "stable"] = "stable"
    """``draft`` = pre-created by the backbone from Abschnitt 25; the owning module refines it."""


class Threshold(Model):
    value: float | int | str
    source: str = Field(pattern=SOURCE_RE.pattern)
    description: str = ""


class RatingPoint(Model):
    x: float
    rating: float = Field(ge=0.5, le=5.5)
    source: str = Field(pattern=SOURCE_RE.pattern)


class SubRatingSpec(Model):
    id: NonEmptyStr
    metric_id: NonEmptyStr
    dimension: Dimension
    kind: Literal["piecewise_linear", "risk_profile"]
    points: tuple[RatingPoint, ...] = ()
    weight: float = Field(default=1.0, ge=0.0)


class GradingFile(Model):
    """``rules/grading/<modul>.yaml``."""

    module: NonEmptyStr
    thresholds: dict[str, Threshold] = Field(default_factory=dict)
    sub_ratings: tuple[SubRatingSpec, ...] = ()


class LiteratureEntry(Model):
    id: NonEmptyStr
    citation: NonEmptyStr
    verified: bool = False
    """[VERIFIZIEREN] bibliographic data checked against the primary source."""
    url: str | None = None


class RuleCatalog(Model):
    """All rules, metrics, grading files and literature, validated (IDs unique, references resolvable)."""

    rules: dict[str, RuleDef]
    metrics: dict[str, MetricDef]
    grading: dict[str, GradingFile]
    """File name (``structure.yaml``) → content."""
    literature: dict[str, LiteratureEntry]
    version: NonEmptyStr
    """sha256 over the canonical content of ``rules/`` (part of the ``config_hash``)."""

    def rule(self, rule_id: str) -> RuleDef:
        try:
            return self.rules[rule_id]
        except KeyError as exc:
            raise KeyError(f"unknown rule {rule_id!r}; new rule IDs require a CCR (Abschnitt 25)") from exc

    def metric(self, metric_id: str) -> MetricDef:
        try:
            return self.metrics[metric_id]
        except KeyError as exc:
            raise KeyError(f"unknown metric {metric_id!r}") from exc

    def threshold(self, ref: str) -> Threshold:
        """Resolve ``grading/<file>.yaml#<key>``."""
        file_part, _, key = ref.partition("#")
        name = file_part.removeprefix("grading/")
        return self.grading[name].thresholds[key]

    def lint(self, binding_rule_ids: frozenset[str], rule_owner: dict[str, str]) -> list[str]:
        """Return all consistency errors. ``binding_rule_ids`` is the binding list from Abschnitt 25,
        ``rule_owner`` maps rule ID → owning module."""
        errors: list[str] = []
        for rule in self.rules.values():
            if rule.id not in binding_rule_ids:
                errors.append(f"{rule.id}: not in the binding rule list (Abschnitt 25); a CCR is required")
            expected = rule_owner.get(rule.id)
            if expected is not None and rule.module != expected:
                errors.append(f"{rule.id}: module {rule.module!r} but the rule belongs to {expected!r}")
            errors.extend(
                f"{rule.id}: unknown literature id {lit!r}"
                for lit in rule.literature
                if lit not in self.literature
            )
            if rule.thresholds_ref is not None:
                try:
                    self.threshold(rule.thresholds_ref)
                except KeyError:
                    errors.append(f"{rule.id}: thresholds_ref {rule.thresholds_ref!r} does not resolve")
        for metric in self.metrics.values():
            errors.extend(
                f"metric {metric.id}: unknown literature id {lit!r}"
                for lit in metric.literature
                if lit not in self.literature
            )
            if metric.source is not None and not SOURCE_RE.match(metric.source):
                errors.append(f"metric {metric.id}: invalid source {metric.source!r}")
        for name, grading in self.grading.items():
            for spec in grading.sub_ratings:
                if spec.metric_id not in self.metrics:
                    errors.append(f"grading/{name} {spec.id}: unknown metric {spec.metric_id!r}")
            for key, threshold in grading.thresholds.items():
                if threshold.source.startswith(("benchmark:", "heuristic:")):
                    continue
                if threshold.source not in self.literature:
                    errors.append(f"grading/{name}#{key}: source {threshold.source!r} is not a literature id")
        return sorted(errors)
