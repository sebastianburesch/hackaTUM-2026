"""View models of BE-24 (Abschnitt 14.3): ``view.overview``, ``view.findings_index`` and ``view.dimension.<d>``.
Pure projections of the report, the scores, the timeline and the ranked findings – nothing is recomputed."""

from collections import Counter
from collections.abc import Iterable
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.common import Dimension
from app.domain.models.findings import Finding, FindingList
from app.domain.models.graph import ModulePartition
from app.domain.models.history import AuthorTable, CommitLog, RepoHead
from app.domain.models.report import Report
from app.domain.models.rules import RuleCatalog
from app.domain.models.scores import DimensionScore, ScoreSet, score_from_rating
from app.domain.models.timeline import DriftReport, SeriesPoint, TimelineSeriesSet
from app.domain.models.views import (
    DimensionSummary,
    DimensionView,
    EntityRow,
    FacetCount,
    FindingCardData,
    FindingsIndexView,
    HistoryPoint,
    LastCommit,
    MetricContribution,
    OverviewHistory,
    OverviewView,
    SubMetricView,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import NoParams, PipelineStep, StepParams, StepResult
from app.steps.explain.texts import text

REPO = "repo:"
COGNITIVE_SERIES = "cognitive_complexity_mean"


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


def contributions(rules: RuleCatalog, dim: DimensionScore) -> tuple[MetricContribution, ...]:
    """The metrics a dimension score aggregates: weighted mean of the available ratings (BE-21)."""
    total = sum(s.weight for s in dim.sub_ratings) or 1.0
    rows = []
    for sub in dim.sub_ratings:
        definition = rules.metrics.get(sub.metric_id)
        rows.append(
            MetricContribution(
                metric_id=sub.metric_id,
                name=definition.name if definition else sub.metric_id,
                one_liner=definition.one_liner if definition else None,
                definition=definition.definition if definition else None,
                unit=definition.unit if definition else None,
                direction=definition.direction if definition else None,
                value=sub.value,
                score=round(score_from_rating(sub.rating), 6) if sub.rating is not None else None,
                weight=round(sub.weight / total, 6),
            )
        )
    return tuple(sorted(rows, key=lambda r: (-r.weight, r.metric_id)))


def history_points(points: Iterable[SeriesPoint]) -> tuple[HistoryPoint, ...]:
    return tuple(HistoryPoint(sha=p.snapshot_sha, date=p.date, value=p.value) for p in points)


def overview_history(series: TimelineSeriesSet | None, drift: DriftReport | None) -> OverviewHistory:
    if series is None:
        return OverviewHistory()
    repo = {s.metric_id: s for s in series.series if s.entity_id == REPO}

    def of(metric_id: str) -> tuple[HistoryPoint, ...]:
        found = repo.get(metric_id)
        return history_points(found.points) if found is not None else ()

    cutoff = next((e.date for e in series.events if e.kind == "cutoff"), None)
    return OverviewHistory(
        overall=of("score:overall"),
        dimensions={d: points for d in Dimension if (points := of(f"score:{d.value}"))},
        drift_score=history_points(drift.score_series) if drift is not None else (),
        cognitive_complexity=of(COGNITIVE_SERIES),
        cutoff_date=cutoff,
    )


def last_commit(
    ctx: StepContext,
    report: Report,
    head: RepoHead | None,
    log: CommitLog | None,
    authors: AuthorTable | None,
) -> LastCommit:
    repo = report.meta.repos[0] if report.meta.repos else None
    sha = head.sha if head is not None else (repo.commit_sha if repo else ctx.commit_sha)
    record = next((c for c in log.commits if c.sha == sha), None) if log is not None else None
    names = {a.id: a.display_name for a in authors.authors} if authors is not None else {}
    files = record.files if record is not None else ()
    return LastCommit(
        sha=sha,
        date=head.committer_date if head is not None else report.meta.head_date,
        author=names.get(record.author_id) if record is not None else None,
        message=record.subject if record is not None and record.subject else None,
        ref=(head.ref or head.default_branch) if head is not None else None,
        files_changed=len(files) if record is not None else None,
        lines_added=sum(f.added or 0 for f in files) if record is not None else None,
        lines_deleted=sum(f.deleted or 0 for f in files) if record is not None else None,
        commit_count=head.commit_count if head is not None else None,
        url=ctx.links.commit_url(repo.key if repo else "", sha) if ctx.analysis.kind == "repo" else None,
    )


@register_step
class OverviewViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.overview"
    module_id: ClassVar[str] = "be-24"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "2"
    requires: ClassVar[tuple[str, ...]] = ("report",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "scores",
        "timeline.series",
        "timeline.drift",
        "history.commits",
        "history.authors",
        "repo.head",
    )
    provides: ClassVar[tuple[str, ...]] = ("view.overview",)
    Params: ClassVar[type[StepParams]] = NoParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        report = ctx.inputs.get("report", Report)
        scores = ctx.inputs.maybe("scores", ScoreSet)
        weights = dict(scores.weights) if scores is not None else {}
        total = sum(weights.values()) or 1.0
        view = OverviewView(
            overall=report.overall,
            summary=report.summary,
            last_commit=last_commit(
                ctx,
                report,
                ctx.inputs.maybe("repo.head", RepoHead),
                ctx.inputs.maybe("history.commits", CommitLog),
                ctx.inputs.maybe("history.authors", AuthorTable),
            ),
            dimensions=tuple(
                DimensionSummary(
                    dimension=d.dimension,
                    score=d.score,
                    confidence=d.confidence,
                    weight=round(weights.get(d.dimension, 0.0) / total, 6),
                    metrics=contributions(ctx.rules, d),
                )
                for d in report.dimensions
            ),
            history=overview_history(
                ctx.inputs.maybe("timeline.series", TimelineSeriesSet),
                ctx.inputs.maybe("timeline.drift", DriftReport),
            ),
            coverage=report.meta.coverage,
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
    version: ClassVar[str] = "2"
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
                not_iso_note=None if dim.dimension.is_iso25010 else text("not_iso"),
            )
        assert set(artifacts) == {f"view.dimension.{d.value}" for d in Dimension}
        return StepResult(artifacts=artifacts)
