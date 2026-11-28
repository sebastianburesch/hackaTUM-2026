"""``analyze.style_consistency`` (BE-16, [POC: ``measures.style_consistency``]) → ``quality.style`` and ``STD-003``.

Dominant style per language and dimension (weighted by code lines) from the style fingerprints of BE-02
(``universal.files``); per file the share of deviating dimensions with reasons ("indent: tabs statt spaces");
consistency = code-line-weighted share of files fully in the dominant style, overall and per module."""

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.analysis import LanguageStyle, StyleDeviation, StyleProfile
from app.domain.models.findings import Finding
from app.domain.models.graph import ModulePartition
from app.domain.models.parse import LocTable, UniversalFile, UniversalIndex
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.quality._common import (
    REPO,
    code_lines,
    fact,
    metric_table,
    module_lookup,
    module_names,
    pct,
    r6,
    span,
)
from app.steps.quality.conventions import convention_entropy, kind_conventions

DIMENSIONS = ("indent", "indent_width", "line_endings", "quotes", "semicolons", "brace_style")
"""Categorical fingerprint dimensions. ``mixed`` is never dominant and always a deviation."""


@dataclass(frozen=True)
class FileStyle:
    path: str
    language: str
    weight: int
    values: dict[str, str]
    deviations: tuple[str, ...]

    @property
    def share(self) -> float:
        return len(self.deviations) / len(self.values) if self.values else 0.0


def _values(file: UniversalFile) -> dict[str, str]:
    raw = file.style.model_dump(include=set(DIMENSIONS))
    return {dim: str(value) for dim, value in raw.items() if value is not None}


def dominant_styles(files: list[UniversalFile], weight: Callable[[str], int]) -> dict[str, dict[str, str]]:
    """language → dimension → dominant value (code-line weighted, ties broken alphabetically)."""
    votes: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    for file in files:
        for dim, value in _values(file).items():
            if value != "mixed":
                votes[file.language][dim][value] += weight(file.path)
    return {
        language: {
            dim: sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] for dim, c in sorted(dims.items())
        }
        for language, dims in sorted(votes.items())
    }


def file_styles(files: list[UniversalFile], weight: Callable[[str], int]) -> list[FileStyle]:
    dominant = dominant_styles(files, weight)
    result = []
    for file in sorted(files, key=lambda f: f.path):
        values = _values(file)
        expected = dominant.get(file.language, {})
        reasons = tuple(
            f"{dim}: {value} statt {expected[dim]}" if dim in expected else f"{dim}: {value}"
            for dim, value in values.items()
            if value == "mixed" or (dim in expected and value != expected[dim])
        )
        result.append(FileStyle(file.path, file.language, weight(file.path), values, reasons))
    return result


def weighted_consistency(styles: list[FileStyle]) -> float | None:
    considered = [s for s in styles if s.values]
    total = sum(s.weight for s in considered)
    if total == 0:
        return None
    return r6(sum(s.weight for s in considered if not s.deviations) / total)


class StyleParams(StepParams):
    max_deviations: int = Field(default=200, ge=0)
    min_module_files: int = Field(default=3, ge=1)
    max_findings: int = Field(default=5, ge=0)


@register_step
class StyleConsistencyStep(PipelineStep):
    id: ClassVar[str] = "analyze.style_consistency"
    module_id: ClassVar[str] = "be-16"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("universal.files",)
    optional_requires: ClassVar[tuple[str, ...]] = ("model.modules", "metrics.loc", "syntax.files")
    provides: ClassVar[tuple[str, ...]] = (
        "quality.style",
        "metrics/analyze.style_consistency",
        "findings/analyze.style_consistency",
    )
    Params: ClassVar[type[StepParams]] = StyleParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, StyleParams)
        universal = ctx.inputs.get("universal.files", UniversalIndex)
        loc = code_lines(ctx.inputs.maybe("metrics.loc", LocTable))
        sizes = {f.path: max(1, f.indent_complexity_sum) for f in universal.files}

        def weight(path: str) -> int:
            return max(1, loc.get(path, sizes.get(path, 1)))

        files = list(universal.files)
        styles = file_styles(files, weight)
        dominant = dominant_styles(files, weight)
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        module_of = module_lookup(partition)
        by_module: dict[str, list[FileStyle]] = defaultdict(list)
        for style in styles:
            module = module_of(style.path)
            if module is not None:
                by_module[module].append(style)
        module_consistency = {
            m: value
            for m, items in sorted(by_module.items())
            if (value := weighted_consistency(items)) is not None
        }
        syntax = ctx.inputs.maybe("syntax.files", SyntaxIndex)
        entropy = convention_entropy(kind_conventions(list(syntax.files))) if syntax is not None else None
        consistency = weighted_consistency(styles)
        profile = StyleProfile(
            languages=tuple(
                LanguageStyle(
                    language=language,
                    dominant=dims,
                    consistency=weighted_consistency([s for s in styles if s.language == language]) or 0.0,
                )
                for language, dims in dominant.items()
            ),
            deviations=tuple(
                StyleDeviation(path=s.path, deviation_share=r6(s.share), reasons=s.deviations)
                for s in sorted(
                    (s for s in styles if s.deviations), key=lambda s: (-s.share, -s.weight, s.path)
                )[: params.max_deviations]
            ),
            module_consistency=module_consistency,
            convention_entropy=entropy,
            consistency=consistency,
        )
        rows: list[tuple[str, str, float | None]] = [
            ("style_consistency", REPO, consistency),
            ("style_deviating_files", REPO, float(sum(1 for s in styles if s.deviations))),
            ("convention_entropy", REPO, entropy),
        ]
        rows += [("style_consistency", m, v) for m, v in module_consistency.items()]
        rows += [("style_deviation_share", f"file:{s.path}", r6(s.share)) for s in styles if s.deviations]
        findings = self._findings(ctx, params, consistency, by_module, module_consistency, partition)
        return StepResult(
            artifacts={"quality.style": profile}, findings=findings, metrics=metric_table(self.id, rows)
        )

    def _findings(
        self,
        ctx: StepContext,
        params: StyleParams,
        consistency: float | None,
        by_module: dict[str, list[FileStyle]],
        module_consistency: dict[str, float],
        partition: ModulePartition | None,
    ) -> tuple[Finding, ...]:
        if consistency is None:
            return ()
        gap = float(ctx.rules.threshold("grading/quality.yaml#style_module_gap").value)
        names = module_names(partition)
        candidates = sorted(
            (
                (m, value)
                for m, value in module_consistency.items()
                if len(by_module[m]) >= params.min_module_files and consistency - value >= gap
            ),
            key=lambda item: (item[1], item[0]),
        )[: params.max_findings]
        fb = ctx.findings.for_step(self)
        for module, value in candidates:
            deviating = sorted(
                (s for s in by_module[module] if s.deviations), key=lambda s: (-s.share, s.path)
            )
            reasons = Counter(r.split(" statt ")[0] for s in deviating for r in s.deviations)
            top_reasons = [
                f"{reason} ({count}×)"
                for reason, count in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
            ]
            occurrences = tuple(span(ctx, s.path, 1) for s in deviating[:20])
            fb.add(
                rule_id="STD-003",
                entities=(module,),
                facts=(
                    fact(
                        self,
                        "style_consistency",
                        module,
                        value,
                        f"Stil-Konsistenz {pct(value)} (Repo {pct(consistency)})",
                        unit="ratio",
                        spans=occurrences[:5],
                    ),
                ),
                occurrences=occurrences,
                template_vars={
                    "module": names.get(module, module),
                    "consistency": value,
                    "repo_consistency": consistency,
                    "deviating_files": len(deviating),
                    "files": len(by_module[module]),
                    "reasons": ", ".join(top_reasons),
                    "gap": r6(consistency - value),
                },
            )
        return fb.build()
