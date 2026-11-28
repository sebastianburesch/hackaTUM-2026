"""``explain.report`` (BE-24): assembles the ``Report`` – scores with verdict and reasons from the narrative, ranked
top findings, plan, architecture, calibration and ``meta`` (repos, config hash, tool versions, data snapshots,
coverage incl. tiers, import resolution and failed steps, LLM usage). Contains no wall-clock data (Abschnitt 9)."""

from typing import ClassVar
from urllib.parse import urlparse

from app.contracts.stages import Scope, Stage
from app.contracts.steps import STEP_SPECS
from app.domain.models.analysis import Calibration
from app.domain.models.architecture import ArchitectureModel
from app.domain.models.common import Dimension
from app.domain.models.findings import RankedFingerprints
from app.domain.models.graph import ModulePartition
from app.domain.models.history import RepoHead
from app.domain.models.llm import LlmUsageSummary
from app.domain.models.measures import MeasurePlan
from app.domain.models.parse import ImportCoverage, ParseCoverage
from app.domain.models.report import (
    ArchitectureSummary,
    CalibrationSummary,
    CoverageSummary,
    LanguageCoverage,
    NarrativeBundle,
    Report,
    ReportMeta,
    ReportRepo,
    StepGap,
    StyleAlternative,
    ViewRefs,
)
from app.domain.models.scores import ScoreSet
from app.domain.models.views import LlmUsageView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import NoParams, PipelineStep, StepParams, StepResult
from app.steps.explain.texts import text


def report_repos(ctx: StepContext, head: RepoHead | None) -> tuple[ReportRepo, ...]:
    def repo(key: str, url: str | None, sha: str) -> ReportRepo:
        parsed = urlparse(url or "")
        parts = [p for p in parsed.path.removesuffix(".git").split("/") if p]
        return ReportRepo(
            key=key,
            url=url or "",
            host=parsed.hostname or "",
            owner="/".join(parts[:-1]),
            name=parts[-1] if parts else key,
            commit_sha=sha,
            commit_date=head.committer_date if head else ctx.clock.now(),
            ref=head.ref if head else None,
        )

    if ctx.analysis.kind == "system":
        return tuple(repo(key, None, sha) for key, _analysis, sha in ctx.analysis.system_parts)
    return (repo(ctx.analysis.repo_key, ctx.analysis.repo_url, head.sha if head else ctx.commit_sha),)


def coverage_summary(ctx: StepContext) -> CoverageSummary:
    parse = ctx.inputs.maybe("coverage.parse", ParseCoverage)
    imports = ctx.inputs.maybe("coverage.imports", ImportCoverage)
    return CoverageSummary(
        languages=tuple(
            LanguageCoverage(language=r.language, tier=r.tier, files=r.files, code_lines=r.code_lines)
            for r in sorted(parse.rows if parse else (), key=lambda r: (r.language, r.tier.value))
        ),
        import_resolution_rate=imports.resolution_rate if imports else None,
        gaps=tuple(
            StepGap(step_id=n.step_id, module_id=n.module_id, status=n.status, reason=n.reason)
            for n in ctx.run.coverage_notes
        ),
        stubbed_keys=tuple(sorted(ctx.run.stubbed_keys)),
    )


def calibration_summary(calibration: Calibration | None, statement: str) -> CalibrationSummary | None:
    if calibration is None:
        return None
    return CalibrationSummary(
        precision_at_10=calibration.precision_at_10,
        lift=calibration.lift,
        spearman_rho=calibration.spearman_rho,
        statement=statement,
    )


def view_keys(kind: str) -> tuple[str, ...]:
    """Concrete view keys the pipeline produces for this analysis kind (wildcard views are listed by the API)."""
    keys = {
        key
        for spec in STEP_SPECS
        if kind in spec.analysis_kinds and spec.enabled_by_default
        for key in spec.provides
        if key.startswith("view.") and "*" not in key
    }
    keys |= {f"view.dimension.{d.value}" for d in Dimension}
    return tuple(sorted(keys))


@register_step
class ReportStep(PipelineStep):
    id: ClassVar[str] = "explain.report"
    module_id: ClassVar[str] = "be-24"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = (
        "scores",
        "report.top_findings",
        "report.plan",
        "report.narrative",
        "findings.ranked_input",
    )
    optional_requires: ClassVar[tuple[str, ...]] = (
        "model.architecture",
        "model.modules",
        "evolution.calibration",
        "coverage.parse",
        "coverage.imports",
        "timeline.series",
        "timeline.drift",
        "judge.judgements",
        "judge.module_labels",
        "repo.head",
        "structure.summary",
        "view.llm_usage",
    )
    provides: ClassVar[tuple[str, ...]] = ("report",)
    Params: ClassVar[type[StepParams]] = NoParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        scores = ctx.inputs.get("scores", ScoreSet)
        ranked = ctx.inputs.get("report.top_findings", RankedFingerprints)
        bundle = ctx.inputs.get("report.narrative", NarrativeBundle)
        sections = {s.id: s for s in bundle.narrative.sections}
        architecture = ctx.inputs.maybe("model.architecture", ArchitectureModel)
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        usage_view = ctx.inputs.maybe("view.llm_usage", LlmUsageView)
        head = ctx.inputs.maybe("repo.head", RepoHead)
        calibration_section = sections.get("calibration")
        verdict_section = sections.get("verdict")
        meta = ReportMeta(
            product_name=ctx.run.product_name,
            kind=ctx.analysis.kind,
            repos=report_repos(ctx, head),
            head_date=ctx.clock.now(),
            config_hash=ctx.analysis.config_hash,
            pipeline_version=ctx.run.pipeline_version,
            tool_versions=dict(sorted(ctx.run.tool_versions.items())),
            # data_snapshots stay empty: DataSnapshotPort.used() only knows the snapshots fetched in this process
            # (empty on step-cache hits), which would make the report differ between cold and warm runs. The
            # analysis meta of the API lists them (Abschnitt 16.1).
            coverage=coverage_summary(ctx),
            llm_usage=usage_view.usage if usage_view else LlmUsageSummary(enabled=False, provider="none"),
            locale=ctx.run.locale,
        )
        dimensions = tuple(
            d.model_copy(update={"reason": sections[f"dimension.{d.dimension.value}"].text})
            if f"dimension.{d.dimension.value}" in sections
            else d
            for d in scores.dimensions
        )
        if architecture is not None:
            arch = ArchitectureSummary(
                style=architecture.style,
                confidence=architecture.confidence,
                alternatives=tuple(
                    StyleAlternative(style=a.style, fit=a.fit)
                    for a in architecture.alternatives
                    if a.style != architecture.style
                ),
                layers=tuple(layer.value for layer in architecture.layer_order),
                module_count=len(partition.modules) if partition else 0,
            )
        else:
            arch = ArchitectureSummary(
                style="derived", confidence=0.0, module_count=len(partition.modules) if partition else 0
            )
        report = Report(
            meta=meta,
            overall=scores.overall.model_copy(
                update={"verdict": verdict_section.text if verdict_section else ""}
            ),
            dimensions=dimensions,
            top_findings=ranked.top,
            plan=ctx.inputs.get("report.plan", MeasurePlan),
            architecture=arch,
            narrative=bundle.narrative,
            management_summary=bundle.management_summary,
            calibration=calibration_summary(
                ctx.inputs.maybe("evolution.calibration", Calibration),
                calibration_section.text if calibration_section else text(ctx.run.locale, "calibration_none"),
            ),
            views=ViewRefs(keys=view_keys(ctx.analysis.kind)),
        )
        return StepResult(artifacts={"report": report})
