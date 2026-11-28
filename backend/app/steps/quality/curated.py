"""``analyze.curated_rules`` (BE-16, [POC: ``rules.yml``]): ≤ 20 curated, cross-language pattern rules from
``rules/curated/*.yaml`` → ``PAT-001`` grouped per (rule, module), dimension from the rule.

Matching is pure Python (no ast-grep process): structural facts from ``syntax.files`` (annotations, visibility,
field types, raw plugin facts) plus line-anchored regular expressions on the comment-masked source text. Source
files are only *read* (2.1). Both matcher kinds are combined per rule, occurrences are merged per line, so a rule
still works when a plugin does not deliver annotations (tier ``broad``/``universal``)."""

import fnmatch
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from typing import ClassVar, Literal

import yaml
from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.fingerprint import grouped_anchor
from app.domain.models.common import Dimension, Model, NonEmptyStr, Severity
from app.domain.models.findings import Finding
from app.domain.models.graph import ModulePartition
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile, SourceRole
from app.domain.models.syntax import SyntaxFile, SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.quality._common import (
    CURATED_RULES,
    REPO,
    fact,
    line_of,
    mask_comments,
    metric_table,
    module_lookup,
    module_names,
    note,
    span,
)

_EXT_LANGUAGE = {
    ".java": "java",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".py": "python",
    ".go": "go",
}


class RegexMatcher(Model):
    pattern: NonEmptyStr
    file_must_match: str | None = None
    file_must_not_match: str | None = None
    paths: tuple[str, ...] = ()


class SyntaxMatcher(Model):
    kind: Literal["field_annotation", "private_method_annotation", "annotated_type_field"]
    annotations: tuple[str, ...]
    type_pattern: str | None = None


class CuratedRule(Model):
    id: NonEmptyStr
    title: NonEmptyStr
    severity: Severity
    dimension: Dimension
    languages: tuple[str, ...]
    rationale: NonEmptyStr
    fix: NonEmptyStr
    source: NonEmptyStr
    production_only: bool = False
    regex: RegexMatcher | None = None
    syntax: SyntaxMatcher | None = None
    raw_fact: str | None = None


MAX_RULES = 20
ANNOTATION_GAP = 3


@cache
def load_curated_rules() -> tuple[CuratedRule, ...]:
    rules: list[CuratedRule] = []
    for path in sorted(CURATED_RULES.glob("*.yaml")):
        rules.extend(CuratedRule.model_validate(raw) for raw in yaml.safe_load(path.read_text("utf-8")) or [])
    ids = [r.id for r in rules]
    if len(set(ids)) != len(ids) or len(rules) > MAX_RULES:
        raise ValueError(f"rules/curated: rule ids must be unique and at most {MAX_RULES} rules")
    return tuple(rules)


@dataclass(frozen=True, order=True)
class Hit:
    path: str
    line: int


def language_of(file: InventoryFile) -> str | None:
    ext = "." + file.path.rsplit(".", 1)[-1].lower() if "." in file.path else ""
    return _EXT_LANGUAGE.get(ext) or file.language


def syntax_hits(rule: CuratedRule, syntax: SyntaxFile | None) -> set[int]:
    lines: set[int] = set()
    if syntax is None:
        return lines
    if rule.raw_fact is not None:
        lines.update(int(v) for v in syntax.raw_facts.get(rule.raw_fact, ()) if str(v).isdigit())
    matcher = rule.syntax
    if matcher is None:
        return lines
    wanted = set(matcher.annotations)
    if matcher.kind == "field_annotation":
        lines.update(f.span.start_line for f in syntax.fields if wanted & set(f.annotations))
    elif matcher.kind == "private_method_annotation":
        lines.update(
            fn.span.start_line
            for fn in syntax.functions
            if wanted & set(fn.annotations) and not fn.is_public and re.search(r"\bprivate\b", fn.signature)
        )
    else:
        type_re = re.compile(matcher.type_pattern or ".")
        owners = {t.qualified_name for t in syntax.types if wanted & set(t.annotations)}
        lines.update(
            f.span.start_line
            for f in syntax.fields
            if f.owner_type in owners and f.type_name is not None and type_re.search(f.type_name)
        )
    return lines


def regex_hits(matcher: RegexMatcher, path: str, text: str, language: str | None) -> set[int]:
    name = path.rsplit("/", 1)[-1]
    if matcher.paths and not any(fnmatch.fnmatchcase(name, p) for p in matcher.paths):
        return set()
    masked = mask_comments(text, language)
    if matcher.file_must_match and not re.search(matcher.file_must_match, masked, re.M):
        return set()
    if matcher.file_must_not_match and re.search(matcher.file_must_not_match, masked, re.M):
        return set()
    return {line_of(masked, m.start()) for m in re.finditer(matcher.pattern, masked, re.M)}


class CuratedParams(StepParams):
    max_findings: int = Field(default=20, ge=0)
    max_occurrences: int = Field(default=50, ge=1)
    max_file_bytes: int = Field(default=512 * 1024, ge=1)


@register_step
class CuratedRulesStep(PipelineStep):
    id: ClassVar[str] = "analyze.curated_rules"
    module_id: ClassVar[str] = "be-16"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("inventory.files",)
    optional_requires: ClassVar[tuple[str, ...]] = ("syntax.files", "model.modules")
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.curated_rules", "findings/analyze.curated_rules")
    optional: ClassVar[bool] = True
    Params: ClassVar[type[StepParams]] = CuratedParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, CuratedParams)
        rules = load_curated_rules()
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        syntax_index = ctx.inputs.maybe("syntax.files", SyntaxIndex)
        syntax = syntax_index.by_path() if syntax_index is not None else {}
        non_production = ctx.findings.non_production
        languages = {lang for rule in rules for lang in rule.languages}
        hits: dict[str, set[Hit]] = defaultdict(set)
        unreadable = 0
        for file in inventory.analyzed():
            language = language_of(file)
            if language not in languages or file.size > params.max_file_bytes:
                continue
            # "production" = source code outside tests and tooling paths; example paths still count (a package named
            # ``de.example`` must not switch the rules off)
            production = (
                file.file_class is FileClass.SOURCE
                and file.role is not SourceRole.TOOLING
                and not non_production.tooling.matches(file.path)
                and not non_production.test.matches(file.path)
            )
            text: str | None = None
            for rule in rules:
                if language not in rule.languages or (rule.production_only and not production):
                    continue
                lines = syntax_hits(rule, syntax.get(file.path))
                if rule.regex is not None and ctx.workdir is not None:
                    if text is None:
                        try:
                            text = ctx.read_source(file.path, params.max_file_bytes).decode(
                                "utf-8", "replace"
                            )
                        except (OSError, ValueError, PermissionError):
                            unreadable += 1
                            text = ""
                    # a regex hit on the annotation line a few lines above a structural hit is the same occurrence
                    lines |= {
                        r
                        for r in regex_hits(rule.regex, file.path, text, language)
                        if not any(0 <= s - r <= ANNOTATION_GAP for s in lines)
                    }
                hits[rule.id].update(Hit(file.path, line) for line in lines)
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        findings, rows = self._report(ctx, params, rules, hits, partition)
        coverage = None
        if ctx.workdir is None:
            coverage = note(self, "reduced", "kein Checkout: nur strukturelle Regeln aus syntax.files")
        elif unreadable:
            coverage = note(self, "reduced", f"{unreadable} Dateien nicht lesbar")
        return StepResult(findings=findings, metrics=metric_table(self.id, rows), coverage=coverage)

    def _report(
        self,
        ctx: StepContext,
        params: CuratedParams,
        rules: Iterable[CuratedRule],
        hits: dict[str, set[Hit]],
        partition: ModulePartition | None,
    ) -> tuple[tuple[Finding, ...], list[tuple[str, str, float | None]]]:
        module_of = module_lookup(partition)
        names = module_names(partition)
        rows: list[tuple[str, str, float | None]] = []
        groups: list[tuple[CuratedRule, str, list[Hit]]] = []
        total = 0
        for rule in rules:
            found = sorted(hits.get(rule.id, ()))
            total += len(found)
            rows.append(("curated_rule_hits", f"sym:curated:{rule.id}", float(len(found))))
            by_module: dict[str, list[Hit]] = defaultdict(list)
            for hit in found:
                by_module[module_of(hit.path) or REPO].append(hit)
            for module, items in by_module.items():
                groups.append((rule, module, items))
                if module != REPO:
                    rows.append(("curated_hits", module, float(len(items))))
        rows.append(("curated_hits", REPO, float(total)))
        groups.sort(key=lambda g: (-g[0].severity.rank, -len(g[2]), g[0].id, g[1]))
        fb = ctx.findings.for_step(self)
        for rule, module, items in groups[: params.max_findings]:
            occurrences = tuple(span(ctx, h.path, h.line) for h in items[: params.max_occurrences])
            files = sorted({h.path for h in items})
            facts = (
                fact(
                    self,
                    "curated_hits",
                    module,
                    len(items),
                    f"{len(items)}× „{rule.title}“ in {len(files)} Dateien",
                    unit="occurrences",
                    spans=occurrences[:5],
                ),
            )
            fb.add(
                rule_id="PAT-001",
                entities=(module,),
                facts=facts,
                occurrences=occurrences,
                anchor=grouped_anchor(f"curated:{rule.id}", module),
                dimension=rule.dimension,
                template_vars={
                    "pattern": rule.title,
                    "pattern_id": rule.id,
                    "count": len(items),
                    "files": len(files),
                    "module": names.get(module, "Repository"),
                    "rationale": rule.rationale,
                    "fix_example": rule.fix,
                    "curated_severity": rule.severity.value,
                },
                tags=("curated", rule.id),
            )
        return fb.build(), rows
