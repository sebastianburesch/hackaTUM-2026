"""``judge.select`` (BE-23): top-K findings by the deterministic priority with the diversity rule of
``ranking`` (max. 2 per rule and per module, refilled with the best skipped ones). The LLM never sees more than
these K findings, and the selection never depends on an LLM (Abschnitt 2.4)."""

from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.ranks import RankItem, diversify
from app.domain.models.findings import Finding, FindingList
from app.domain.models.graph import ModulePartition
from app.domain.models.llm import JudgeCandidates
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult


class SelectParams(StepParams):
    top_k: int = Field(default=10, ge=0)
    max_same_rule: int = Field(default=2, ge=1)
    max_same_module: int = Field(default=2, ge=1)
    """[POC] mirrors ``pipeline.yaml#ranking`` (steps only receive their own block, CCR-0003)."""


def _module(finding: Finding, assignment: dict[str, str]) -> str:
    for entity in finding.entity_ids:
        if entity.startswith("module:"):
            return entity
    for entity in finding.entity_ids:
        if entity in assignment:
            return assignment[entity]
    return finding.entity_ids[0]


def select_candidates(
    findings: FindingList, partition: ModulePartition | None, params: SelectParams
) -> tuple[str, ...]:
    assignment = partition.assignment if partition else {}
    items = [
        RankItem(
            key=f.fingerprint,
            priority=f.priority,
            rule_id=f.rule_id,
            module=_module(f, assignment),
            node=f.entity_ids[0],
        )
        for f in findings.findings
    ]
    chosen = diversify(items, params.top_k, params.max_same_rule, params.max_same_module)
    return tuple(i.key for i in chosen)


@register_step
class JudgeSelectStep(PipelineStep):
    id: ClassVar[str] = "judge.select"
    module_id: ClassVar[str] = "be-23"
    stage = Stage.JUDGE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("findings.ranked_input",)
    optional_requires: ClassVar[tuple[str, ...]] = ("model.modules",)
    provides: ClassVar[tuple[str, ...]] = ("judge.candidates",)
    Params: ClassVar[type[StepParams]] = SelectParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, SelectParams)
        fingerprints = select_candidates(
            ctx.inputs.get("findings.ranked_input", FindingList),
            ctx.inputs.maybe("model.modules", ModulePartition),
            params,
        )
        return StepResult(
            artifacts={"judge.candidates": JudgeCandidates(fingerprints=fingerprints)},
            message=f"{len(fingerprints)} candidates",
        )
