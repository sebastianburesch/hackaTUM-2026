"""``explain.view.team`` (BE-15): view model of the team page (FE-07). Authors appear only as counts."""

from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.ids import path_of
from app.domain.models.analysis import KnowledgeSummary
from app.domain.models.findings import Finding, FindingList
from app.domain.models.metrics import MetricTable
from app.domain.models.views import EntityRow, FindingCardData, TeamView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult

PROXY_NOTE = (
    "Sozio-technische Kongruenz ist ein Proxy: Abstimmung wird aus zeitnahen Änderungen am selben Modul "
    "abgeleitet (30 Tage), nicht aus Kommunikation (Cataldo et al. 2008)."
)
_OWN_FINDINGS = ("findings/analyze.ownership", "findings/analyze.conway", "findings/analyze.many_cooks")


def _card(finding: Finding, rank: int | None) -> FindingCardData:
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
    )


class TeamViewParams(StepParams):
    max_cards: int = Field(default=20, ge=1)


@register_step
class TeamViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.team"
    module_id: ClassVar[str] = "be-15"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("knowledge.summary",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "findings.ranked_input",
        *_OWN_FINDINGS,
        "metrics/analyze.ownership",
        "metrics/analyze.conway",
    )
    provides: ClassVar[tuple[str, ...]] = ("view.team",)
    Params: ClassVar[type[StepParams]] = TeamViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, TeamViewParams)
        summary = ctx.inputs.get("knowledge.summary", KnowledgeSummary)
        ranked = ctx.inputs.maybe("findings.ranked_input", FindingList)
        findings: list[tuple[Finding, int | None]]
        if ranked is not None:
            # ranked order: priority descending, ties by fingerprint (as explain.rank)
            ordered = sorted(
                (f for f in ranked.findings if f.rule_id.startswith("KNO-")),
                key=lambda f: (-f.priority, f.fingerprint),
            )
            findings = [(f, i) for i, f in enumerate(ordered, start=1)]
        else:
            own = [
                f
                for key in _OWN_FINDINGS
                for f in (ctx.inputs.maybe(key, FindingList) or FindingList(findings=())).findings
            ]
            own.sort(key=lambda f: (-f.severity.rank, f.rule_id, f.fingerprint))
            findings = [(f, None) for f in own]

        def cards(rule_id: str) -> tuple[FindingCardData, ...]:
            return tuple(_card(f, rank) for f, rank in findings if f.rule_id == rule_id)[: params.max_cards]

        ownership = ctx.inputs.maybe("metrics/analyze.ownership", MetricTable)
        island_values = ownership.values("knowledge_island_share") if ownership is not None else {}
        islands = tuple(
            EntityRow(
                entity_id=fid,
                label=path_of(fid) or fid,
                values={"knowledge_island_share": share},
                finding_fingerprints=tuple(
                    f.fingerprint
                    for f, _rank in findings
                    if f.rule_id == "KNO-002" and any(fa.entity_id == fid for fa in f.facts)
                ),
            )
            for fid, share in sorted(island_values.items(), key=lambda x: (-(x[1] or 0.0), x[0]))
        )
        congruence = summary.congruence
        if congruence is None:
            conway = ctx.inputs.maybe("metrics/analyze.conway", MetricTable)
            congruence = conway.repo_value("socio_technical_congruence") if conway is not None else None
        view = TeamView(
            truck_factor=summary.truck_factor,
            modules=summary.modules,
            orphaned_hotspots=cards("KNO-001"),
            knowledge_islands=islands,
            many_cooks=cards("KNO-004"),
            conway_gaps=cards("KNO-003"),
            congruence=congruence,
            proxy_note=PROXY_NOTE,
        )
        return StepResult(artifacts={"view.team": view})
