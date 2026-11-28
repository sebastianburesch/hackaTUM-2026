"""``explain.rank`` (BE-24): final deterministic ranking (Abschnitt 26).

Order = the priority from the one priority function (``findings.ranked_input``, BE-22), ties by fingerprint; the LLM
never influences it (Abschnitt 2.4). Top-N with the diversity rule (max. 2 per rule and per module) for the overview,
and a fix-first list that bundles findings at the same node ("PaymentService: Zyklus + Hub + Hotspot"; priority =
maximum plus a bonus per additional signal) [POC]."""

from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.ranks import RankItem, bundle_by_node, diversify
from app.domain.models.findings import Finding, FindingList, RankedEntry, RankedFingerprints
from app.domain.models.graph import ModulePartition
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult


class RankParams(StepParams):
    top_n: int = Field(default=5, ge=1)
    fix_first_n: int = Field(default=10, ge=1)
    max_same_rule_in_top: int = Field(default=2, ge=1)
    max_same_module_in_top: int = Field(default=2, ge=1)
    """[POC] mirrors ``pipeline.yaml#ranking`` (steps only receive their own block, CCR-0003)."""
    bundle_bonus: float = Field(default=0.1, ge=0.0)


def module_of(finding: Finding, assignment: dict[str, str]) -> str:
    """Module for the diversity rule: an explicit module entity, else the module of the first file, else the
    primary entity itself."""
    for entity in finding.entity_ids:
        if entity.startswith("module:"):
            return entity
    for entity in finding.entity_ids:
        if entity in assignment:
            return assignment[entity]
    return finding.entity_ids[0]


def rank_items(findings: FindingList, partition: ModulePartition | None) -> list[RankItem]:
    assignment = partition.assignment if partition else {}
    return [
        RankItem(
            key=f.fingerprint,
            priority=f.priority,
            rule_id=f.rule_id,
            module=module_of(f, assignment),
            node=f.entity_ids[0],
        )
        for f in findings.findings
    ]


@register_step
class RankStep(PipelineStep):
    id: ClassVar[str] = "explain.rank"
    module_id: ClassVar[str] = "be-24"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("findings.ranked_input",)
    optional_requires: ClassVar[tuple[str, ...]] = ("model.modules",)
    provides: ClassVar[tuple[str, ...]] = ("report.top_findings",)
    Params: ClassVar[type[StepParams]] = RankParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, RankParams)
        items = rank_items(
            ctx.inputs.get("findings.ranked_input", FindingList),
            ctx.inputs.maybe("model.modules", ModulePartition),
        )
        top = diversify(items, params.top_n, params.max_same_rule_in_top, params.max_same_module_in_top)
        bundles = bundle_by_node(items, params.bundle_bonus)[: params.fix_first_n]
        ranked = RankedFingerprints(
            top=tuple(i.key for i in top),
            fix_first=tuple(
                RankedEntry(rank=i, fingerprint=b.primary, bundled=b.bundled, priority=round(b.priority, 6))
                for i, b in enumerate(bundles, start=1)
            ),
        )
        return StepResult(artifacts={"report.top_findings": ranked})
