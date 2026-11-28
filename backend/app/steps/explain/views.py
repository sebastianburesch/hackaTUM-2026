"""View models of BE-24 (Abschnitt 14.3): ``view.overview``, ``view.findings_index``, ``view.dimension.<d>`` and
``view.methodology``. Pure projections of the report and the ranked findings – nothing is recomputed."""

from collections import Counter
from collections.abc import Iterable
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.common import Dimension, Grade
from app.domain.models.findings import Finding, FindingList, RankedFingerprints
from app.domain.models.graph import ModulePartition
from app.domain.models.report import Report
from app.domain.models.rules import RuleCatalog
from app.domain.models.scores import ScoreSet
from app.domain.models.timeline import DriftReport
from app.domain.models.views import (
    DimensionView,
    DriftTeaser,
    EntityRow,
    FacetCount,
    FindingCardData,
    FindingsIndexView,
    Hero,
    LiteratureView,
    MethodologyView,
    OverviewView,
    PlanTeaser,
    RuleSummary,
    SubMetricView,
    ThresholdView,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import NoParams, PipelineStep, StepParams, StepResult
from app.steps.explain.narrative import BAD_DRIFT, GOOD_DRIFT
from app.steps.explain.texts import grade_label, text


def card(finding: Finding, rank: int | None = None, bundled: tuple[str, ...] = ()) -> FindingCardData:
    return FindingCardData(
        fingerprint=finding.fingerprint,
        rank=rank,
        rule_id=finding.rule_id,
        title=finding.title,
        summary=finding.summary,
        dimension=finding.dimension,
        severity=finding.severity,
        is_candidate=finding.is_candidate,
        impact=next((i for i in finding.impact if i.dimension == "overall"), None),
        effort=finding.effort,
        verdict=finding.judgement.verdict if finding.judgement else None,
        primary_entity=finding.entity_ids[0],
        primary_span=finding.primary_span,
        bundled=bundled,
    )


def ordered(findings: FindingList) -> list[Finding]:
    """Ranked order of all findings: priority descending, ties by fingerprint (same order as ``explain.rank``)."""
    return sorted(findings.findings, key=lambda f: (-f.priority, f.fingerprint))


@register_step
class OverviewViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.overview"
    module_id: ClassVar[str] = "be-24"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("report",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "findings.ranked_input",
        "timeline.drift",
        "view.graph.*",
        "report.top_findings",
    )
    provides: ClassVar[tuple[str, ...]] = ("view.overview",)
    Params: ClassVar[type[StepParams]] = NoParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        locale = ctx.run.locale
        report = ctx.inputs.get("report", Report)
        findings = ctx.inputs.maybe("findings.ranked_input", FindingList)
        ranked = ctx.inputs.maybe("report.top_findings", RankedFingerprints)
        drift = ctx.inputs.maybe("timeline.drift", DriftReport)
        by_fp = {f.fingerprint: f for f in findings.findings} if findings else {}
        bundles = {e.fingerprint: e.bundled for e in ranked.fix_first} if ranked else {}
        cards = tuple(
            card(by_fp[fp], i, bundles.get(fp, ()))
            for i, fp in enumerate(report.top_findings, start=1)
            if fp in by_fp
        )
        graph_keys = sorted(ctx.inputs.keys("view.graph.*"))
        module_keys = [k for k in graph_keys if k.startswith("view.graph.module.")]
        repo = report.meta.repos[0] if report.meta.repos else None
        drift_teaser = None
        if drift is not None and drift.metrics:
            drift_teaser = DriftTeaser(
                bad=sum(m.status in BAD_DRIFT for m in drift.metrics),
                good=sum(m.status in GOOD_DRIFT for m in drift.metrics),
                since_label=text(locale, "drift_since"),
            )
        plan = report.plan
        view = OverviewView(
            hero=Hero(
                overall=report.overall,
                grade_label=grade_label(locale, report.overall.grade),
                management_summary=report.management_summary,
                commit_sha=repo.commit_sha if repo else ctx.commit_sha,
                commit_date=repo.commit_date if repo else report.meta.head_date,
                coverage=report.meta.coverage,
            ),
            dimensions=report.dimensions,
            top_findings=cards,
            plan_teaser=PlanTeaser(
                statement=plan.statement,
                from_grade=report.overall.grade,
                to_grade=Grade(plan.grade_path[-1]) if plan.grade_path else None,
                measure_count=len(plan.measures),
                matrix=plan.matrix,
            ),
            mini_map_view_key=(module_keys or graph_keys)[0] if graph_keys else None,
            drift_teaser=drift_teaser,
        )
        return StepResult(artifacts={"view.overview": view})


def facet(values: Iterable[str]) -> tuple[FacetCount, ...]:
    return tuple(FacetCount(value=k, count=n) for k, n in sorted(Counter(values).items()))


@register_step
class FindingsIndexViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.findings_index"
    module_id: ClassVar[str] = "be-24"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("findings.ranked_input",)
    optional_requires: ClassVar[tuple[str, ...]] = ("model.modules",)
    provides: ClassVar[tuple[str, ...]] = ("view.findings_index",)
    Params: ClassVar[type[StepParams]] = NoParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        findings = ctx.inputs.get("findings.ranked_input", FindingList).findings
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        assignment = partition.assignment if partition else {}

        def modules(f: Finding) -> set[str]:
            return {e for e in f.entity_ids if e.startswith("module:")} | {
                assignment[e] for e in f.entity_ids if e in assignment
            }

        view = FindingsIndexView(
            total=len(findings),
            dimensions=facet(f.dimension.value for f in findings),
            severities=facet(f.severity.value for f in findings),
            rules=facet(f.rule_id for f in findings),
            modules=facet(m for f in findings for m in modules(f)),
            candidates=sum(f.is_candidate for f in findings),
        )
        return StepResult(artifacts={"view.findings_index": view})


class DimensionViewParams(StepParams):
    max_findings: int = Field(default=20, ge=0)


def entity_label(entity_id: str) -> str:
    rest = entity_id.split(":", 1)[-1]
    return rest.rsplit("/", 1)[-1].rsplit(":", 1)[-1] or entity_id


@register_step
class DimensionViewsStep(PipelineStep):
    id: ClassVar[str] = "explain.view.dimensions"
    module_id: ClassVar[str] = "be-24"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("scores",)
    optional_requires: ClassVar[tuple[str, ...]] = ("findings.ranked_input", "report")
    provides: ClassVar[tuple[str, ...]] = ("view.dimension.*",)
    Params: ClassVar[type[StepParams]] = DimensionViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, DimensionViewParams)
        report = ctx.inputs.maybe("report", Report)
        dimensions = report.dimensions if report else ctx.inputs.get("scores", ScoreSet).dimensions
        findings = ctx.inputs.maybe("findings.ranked_input", FindingList)
        ranked_findings = ordered(findings) if findings else []
        artifacts = {}
        for dim in dimensions:
            subs = tuple(
                SubMetricView(
                    rating=s,
                    definition=ctx.rules.metrics.get(s.metric_id),
                    contributors=tuple(
                        EntityRow(entity_id=e, label=entity_label(e), values={}) for e in s.contributors
                    ),
                )
                for s in dim.sub_ratings
            )
            cards = tuple(card(f) for f in ranked_findings if f.dimension is dim.dimension)[
                : params.max_findings
            ]
            artifacts[f"view.dimension.{dim.dimension.value}"] = DimensionView(
                score=dim,
                sub_metrics=subs,
                findings=cards,
                not_iso_note=None if dim.dimension.is_iso25010 else text(ctx.run.locale, "not_iso"),
            )
        assert set(artifacts) == {f"view.dimension.{d.value}" for d in Dimension}
        return StepResult(artifacts=artifacts)


def thresholds(rules: RuleCatalog) -> tuple[ThresholdView, ...]:
    """All thresholds and rating support points with their source (Abschnitt 2.5: every threshold has a source)."""
    rows = [
        ThresholdView(
            metric_id=f"grading/{name}#{key}", description=t.description, value=t.value, source=t.source
        )
        for name, grading in sorted(rules.grading.items())
        for key, t in sorted(grading.thresholds.items())
    ]
    rows += [
        ThresholdView(
            metric_id=spec.metric_id,
            description=f"{spec.dimension.value}: Note {p.rating:g} bei {p.x:g}",
            value=p.x,
            source=p.source,
        )
        for _name, grading in sorted(rules.grading.items())
        for spec in sorted(grading.sub_ratings, key=lambda s: s.id)
        for p in sorted(spec.points, key=lambda p: p.x)
    ]
    return tuple(rows)


@register_step
class MethodologyViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.methodology"
    module_id: ClassVar[str] = "be-24"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("report",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "coverage.parse",
        "coverage.imports",
        "evolution.calibration",
    )
    provides: ClassVar[tuple[str, ...]] = ("view.methodology",)
    Params: ClassVar[type[StepParams]] = NoParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        report = ctx.inputs.get("report", Report)
        rules = ctx.rules
        view = MethodologyView(
            metrics=tuple(rules.metrics[k] for k in sorted(rules.metrics)),
            rules=tuple(
                RuleSummary(
                    id=r.id,
                    title=r.title_template,
                    dimension=str(r.dimension),
                    module=r.module,
                    literature=r.literature,
                    one_liner=r.explain.one_liner,
                )
                for r in (rules.rules[k] for k in sorted(rules.rules))
            ),
            thresholds=thresholds(rules),
            tool_versions=report.meta.tool_versions,
            data_snapshots=report.meta.data_snapshots,
            determinism=text(ctx.run.locale, "determinism"),
            security_promise=text(ctx.run.locale, "security_promise"),
            robustness=report.meta.robustness,
            calibration=report.calibration,
            coverage=report.meta.coverage,
            literature=tuple(
                LiteratureView(id=e.id, citation=e.citation)
                for e in (rules.literature[k] for k in sorted(rules.literature))
            ),
            llm_usage=report.meta.llm_usage,
        )
        return StepResult(artifacts={"view.methodology": view})
