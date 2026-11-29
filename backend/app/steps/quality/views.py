"""``explain.view.quality_lint`` and ``explain.view.quality_maintenance`` (FE-05 "Quality & Testing")."""

import posixpath
from collections.abc import Iterable
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.analysis import LintSummary, ProcessMetrics, StyleProfile
from app.domain.models.findings import FindingList
from app.domain.models.views import DeadCodeCandidate, QualityLintView, QualityMaintenanceView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.quality._common import r6

DEAD_CODE_REASON = "No incoming dependency, no endpoint or wiring, and no change in the last {days} days."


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


def lint_density(lint: LintSummary) -> float | None:
    """All lint hits per 1000 code lines (the sum of the per-severity densities)."""
    if not lint.tools:
        return None
    if lint.density_per_kloc:
        return r6(sum(lint.density_per_kloc.values()))
    return 0.0 if lint.total == 0 else None


class LintViewParams(StepParams):
    max_rules: int = Field(default=200, ge=1)


@register_step
class QualityLintViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.quality_lint"
    module_id: ClassVar[str] = "be-16"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "2"
    requires: ClassVar[tuple[str, ...]] = ("quality.lint",)
    optional_requires: ClassVar[tuple[str, ...]] = ("quality.style",)
    provides: ClassVar[tuple[str, ...]] = ("view.quality.lint",)
    Params: ClassVar[type[StepParams]] = LintViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, LintViewParams)
        lint = ctx.inputs.get("quality.lint", LintSummary)
        style = ctx.inputs.maybe("quality.style", StyleProfile)
        view = QualityLintView(
            mode=lint.mode,
            lint_density_per_kloc=lint_density(lint),
            density_per_kloc=lint.density_per_kloc,
            rules=lint.top_rules[: params.max_rules],
            tools=lint.tools,
            tools_not_applicable=lint.tools_not_applicable,
            style_consistency=style.consistency if style is not None else None,
        )
        return StepResult(artifacts={"view.quality.lint": view})


class MaintenanceViewParams(StepParams):
    months: int = Field(default=12, ge=1)
    """Window of the process values (commit-weighted monthly means)."""
    window_days: int = Field(default=365, ge=1)
    """Must match ``analyze.dead_code`` (shown in the candidate reason)."""
    max_candidates: int = Field(default=200, ge=1)


@register_step
class QualityMaintenanceViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.quality_maintenance"
    module_id: ClassVar[str] = "be-16"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    optional_requires: ClassVar[tuple[str, ...]] = ("evolution.process", "findings.ranked_input")
    provides: ClassVar[tuple[str, ...]] = ("view.quality.maintenance",)
    Params: ClassVar[type[StepParams]] = MaintenanceViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, MaintenanceViewParams)
        process = ctx.inputs.maybe("evolution.process", ProcessMetrics)
        ranked = ctx.inputs.maybe("findings.ranked_input", FindingList)
        candidates: list[DeadCodeCandidate] = []
        for finding in ranked.findings if ranked else ():
            if finding.rule_id != "MNT-001":
                continue
            module = next((e for e in finding.entity_ids if e.startswith("module:")), None)
            spans = finding.occurrences or ((finding.primary_span,) if finding.primary_span else ())
            for span in spans:
                candidates.append(
                    DeadCodeCandidate(
                        fingerprint=finding.fingerprint,
                        entity_id=f"file:{span.path}",
                        name=posixpath.basename(span.path),
                        module=module,
                        span=span,
                        lines=span.end_line,
                        reason=DEAD_CODE_REASON.format(days=params.window_days),
                        confidence=finding.confidence,
                    )
                )
        candidates.sort(key=lambda c: (-(c.lines or 0), c.entity_id))
        view = QualityMaintenanceView(
            rework_rate=recent_weighted(process, "rework_rate", params.months) if process else None,
            cross_module_commit_share=(
                recent_weighted(process, "cross_module_commit_share", params.months) if process else None
            ),
            dead_code=tuple(candidates[: params.max_candidates]),
        )
        return StepResult(artifacts={"view.quality.maintenance": view})
