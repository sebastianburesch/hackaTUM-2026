"""``explain.view.quality_lint`` (FE-05) and ``explain.view.care`` (FE-07, "Team & Pflege", part maintenance)."""

from collections.abc import Iterable
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.analysis import LintSummary, ProcessMetrics, StyleProfile
from app.domain.models.findings import FindingList
from app.domain.models.inventory import RepoProfile
from app.domain.models.metrics import MetricTable
from app.domain.models.views import CareView, QualityLintView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.quality._common import r6


def fingerprints(findings: FindingList | None, rule_id: str, limit: int) -> tuple[str, ...]:
    """Fingerprints of ``rule_id`` in the ranked order of ``findings.ranked_input`` (never re-ranked here)."""
    if findings is None:
        return ()
    return tuple(f.fingerprint for f in findings.findings if f.rule_id == rule_id)[:limit]


def recent_weighted(process: ProcessMetrics, attribute: str, months: int) -> float | None:
    """Commit-weighted mean of a monthly process value over the last ``months`` months with data."""
    pairs: Iterable[tuple[float, int]] = (
        (value, m.commits)
        for m in process.months[-months:]
        if (value := getattr(m, attribute)) is not None and m.commits > 0
    )
    pairs = list(pairs)
    total = sum(c for _, c in pairs)
    return r6(sum(v * c for v, c in pairs) / total) if total else None


class ViewParams(StepParams):
    max_rows: int = Field(default=50, ge=1)
    months: int = Field(default=12, ge=1)


@register_step
class QualityLintViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.quality_lint"
    module_id: ClassVar[str] = "be-16"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("quality.lint",)
    optional_requires: ClassVar[tuple[str, ...]] = ("findings.ranked_input", "repo.profile", "quality.style")
    provides: ClassVar[tuple[str, ...]] = ("view.quality.lint",)
    Params: ClassVar[type[StepParams]] = ViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ViewParams)
        lint = ctx.inputs.get("quality.lint", LintSummary)
        profile = ctx.inputs.maybe("repo.profile", RepoProfile)
        style = ctx.inputs.maybe("quality.style", StyleProfile)
        ranked = ctx.inputs.maybe("findings.ranked_input", FindingList)
        declared = (
            tuple(
                sorted(
                    f"{s.tool} ({s.path})"
                    + ("" if s.readable_without_execution else " – nur vorhanden, nicht ausgewertet")
                    for s in profile.declared_standards
                )
            )
            if profile is not None
            else ()
        )
        view = QualityLintView(
            mode=lint.mode,
            density_per_kloc=lint.density_per_kloc,
            top_rules=lint.top_rules,
            tools_not_applicable=lint.tools_not_applicable,
            declared_standards=declared,
            convention_entropy=style.convention_entropy if style is not None else None,
            curated_rule_fingerprints=fingerprints(ranked, "PAT-001", params.max_rows),
        )
        return StepResult(artifacts={"view.quality.lint": view})


@register_step
class CareViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.care"
    module_id: ClassVar[str] = "be-16"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    optional_requires: ClassVar[tuple[str, ...]] = (
        "quality.style",
        "quality.lint",
        "evolution.process",
        "findings.ranked_input",
        "metrics/analyze.outdated",
    )
    provides: ClassVar[tuple[str, ...]] = ("view.care",)
    Params: ClassVar[type[StepParams]] = ViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ViewParams)
        style = ctx.inputs.maybe("quality.style", StyleProfile)
        lint = ctx.inputs.maybe("quality.lint", LintSummary)
        process = ctx.inputs.maybe("evolution.process", ProcessMetrics)
        ranked = ctx.inputs.maybe("findings.ranked_input", FindingList)
        outdated = ctx.inputs.maybe("metrics/analyze.outdated", MetricTable)
        density = None
        if lint is not None and lint.tools and lint.density_per_kloc is not None:
            density = (
                r6(sum(lint.density_per_kloc.values()))
                if lint.density_per_kloc
                else (0.0 if lint.total == 0 else None)
            )
        view = CareView(
            style_consistency=style.consistency if style is not None else None,
            deviations=style.deviations[: params.max_rows] if style is not None else (),
            lint_density_per_kloc=density,
            rework_rate=recent_weighted(process, "rework_rate", params.months)
            if process is not None
            else None,
            dead_code_fingerprints=fingerprints(ranked, "MNT-001", params.max_rows),
            cross_module_commit_share=(
                recent_weighted(process, "cross_module_commit_share", params.months)
                if process is not None
                else None
            ),
            outdated_dependency_share=outdated.repo_value("outdated_share") if outdated is not None else None,
        )
        return StepResult(artifacts={"view.care": view})
