"""Top actions from the findings (BE-23, "Findings & Actions") and the action for a single finding.

``suggest_actions``: the ``limit`` most relevant findings (ranked order; ``None`` = all) are handed to the LLM as JSON
(``action_suggestion@1``, packet-local refs ``F1``…``Fn``); the model groups them into at most five actions. Every
action must reference at least one given finding – unknown refs are dropped, an action without a valid ref is
discarded. Without an LLM, or when no valid action remains, the findings are grouped deterministically by their fix
pattern (``group_actions``). The LLM never changes the ranking of the findings (Abschnitt 2.4).

``finding_action``: a concrete action for one finding (``finding_action@1``) with the rule's fix text as fallback.
"""

from collections import defaultdict
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.stages import Scope, Stage
from app.domain.models.common import Dimension, Effort, Provenance
from app.domain.models.findings import Finding, FindingList
from app.domain.models.llm import LlmRequest
from app.domain.models.rules import RuleCatalog
from app.domain.models.views import ActionsView, FindingAction, SuggestedAction
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.services import LlmClient

ACTIONS_TEMPLATE = "action_suggestion"
ACTIONS_TEMPLATE_VERSION = "1"
FINDING_ACTION_TEMPLATE = "finding_action"
FINDING_ACTION_TEMPLATE_VERSION = "1"
TEMPLATES_DIR = Path(__file__).resolve().parents[3] / "rules" / "templates" / "judge" / "en"
MAX_ACTIONS = 5
DEFAULT_LIMIT = 100
MAX_TITLE = 120
MAX_DESCRIPTION = 600
MAX_STEPS = 6

PATTERN_TITLES: dict[str, str] = {
    "dependency_inversion": "Invert dependencies that run against the architecture",
    "route_through_module_api": "Route module access through the public module APIs",
    "realign_modules": "Realign the module boundaries",
    "make_dependency_explicit": "Make hidden change dependencies explicit",
    "extract_method": "Break up overly complex functions",
    "extract_function": "Extract duplicated code into shared functions",
    "extract_class": "Split classes with too many responsibilities",
    "upgrade_dependency": "Upgrade vulnerable and outdated dependencies",
    "rotate_secret": "Remove and rotate leaked secrets",
    "secure_pattern": "Replace insecure code patterns",
    "harden_config": "Harden insecure configuration",
    "add_tests": "Add tests for untested, frequently changed code",
    "add_characterization_tests": "Add characterization tests before refactoring",
    "test_with_change": "Change tests together with the production code",
    "knowledge_transfer": "Spread knowledge of single-owner code",
    "assign_owner": "Assign owners to orphaned code",
    "align_teams": "Align team communication with the code dependencies",
    "fix_contract": "Fix broken API contracts between components",
    "remove_dead_code": "Verify and remove dead code",
    "apply_linter_rule": "Fix the most frequent lint violations",
    "apply_formatter": "Apply a shared formatter configuration",
    "naming_convention": "Unify naming conventions",
    "curated_fix": "Fix risky code patterns",
    "clarify_requirements": "Clarify unclear requirements in the code",
}


@cache
def template(template_id: str) -> str:
    return (TEMPLATES_DIR / f"{template_id}.txt").read_text(encoding="utf-8").strip()


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ActionFinding(_Frozen):
    ref: str
    rule_id: str
    title: str
    severity: str
    area: str
    location: str | None = None
    fix_pattern: str | None = None


class ActionsPayload(_Frozen):
    """Request payload ``action_suggestion@1``: finding metadata only, never repository code."""

    instructions: str
    max_actions: int
    findings: tuple[ActionFinding, ...]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActionOut(_Out):
    title: str
    description: str
    finding_refs: list[str]
    effort: Literal["S", "M", "L"]


class ActionsOut(_Out):
    actions: list[ActionOut] = Field(description="At most five actions, most important first.")


class FindingActionPayload(_Frozen):
    instructions: str
    finding: ActionFinding
    summary: str
    facts: tuple[str, ...]
    suggested_fix: str | None = None


class FindingActionOut(_Out):
    title: str
    steps: list[str]


def _location(finding: Finding) -> str | None:
    span = finding.primary_span
    if span is None:
        return None
    path = f"{span.repo}/{span.path}" if span.repo else span.path
    return f"{path}:{span.start_line}"


def _finding_input(ref: str, finding: Finding) -> ActionFinding:
    return ActionFinding(
        ref=ref,
        rule_id=finding.rule_id,
        title=finding.title,
        severity=finding.severity.value,
        area=finding.dimension.value,
        location=_location(finding),
        fix_pattern=finding.fix.pattern if finding.fix else None,
    )


def considered(findings: Sequence[Finding], limit: int | None) -> list[Finding]:
    """The most relevant findings: ranked order (priority descending, ties by fingerprint), at most ``limit``."""
    ordered = sorted(findings, key=lambda f: (-f.priority, f.fingerprint))
    return ordered if limit is None else ordered[:limit]


def _dominant_dimension(findings: Sequence[Finding]) -> Dimension | None:
    weight: dict[Dimension, float] = defaultdict(float)
    for f in findings:
        weight[f.dimension] += f.priority or 0.0
    return max(sorted(weight), key=lambda d: weight[d]) if weight else None


def _effort(findings: Sequence[Finding]) -> Effort | None:
    order = {Effort.S: 0, Effort.M: 1, Effort.L: 2}
    efforts = [f.effort for f in findings if f.effort is not None]
    return max(efforts, key=lambda e: order[e]) if efforts else None


def group_actions(findings: Sequence[Finding], rules: RuleCatalog) -> tuple[SuggestedAction, ...]:
    """Deterministic fallback: group by fix pattern (else rule), rank the groups by summed priority."""
    groups: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        key = f.fix.pattern if f.fix and f.fix.pattern else f"rule:{f.rule_id}"
        groups[key].append(f)
    ranked = sorted(groups.items(), key=lambda kv: (-sum(f.priority or 0.0 for f in kv[1]), kv[0]))
    actions = []
    for index, (key, members) in enumerate(ranked[:MAX_ACTIONS], start=1):
        first = members[0]
        rule = rules.rules.get(first.rule_id)
        title = PATTERN_TITLES.get(key) or (
            f"Address: {first.title}" if len(members) == 1 else f"Address {first.rule_id}"
        )
        description = (first.fix.text if first.fix and first.fix.text else None) or (
            rule.explain.one_liner if rule else first.summary
        )
        actions.append(
            SuggestedAction(
                id=f"a{index}",
                title=title[:MAX_TITLE],
                description=(description or first.summary)[:MAX_DESCRIPTION],
                finding_fingerprints=tuple(f.fingerprint for f in members),
                effort=_effort(members),
                dimension=_dominant_dimension(members),
            )
        )
    return tuple(actions)


def actions_request(findings: Sequence[Finding]) -> tuple[LlmRequest, dict[str, Finding]]:
    refs = {f"F{i}": f for i, f in enumerate(findings, start=1)}
    payload = ActionsPayload(
        instructions=template(ACTIONS_TEMPLATE),
        max_actions=MAX_ACTIONS,
        findings=tuple(_finding_input(ref, f) for ref, f in refs.items()),
    )
    request = LlmRequest(
        purpose="action_suggestion",
        template_id=ACTIONS_TEMPLATE,
        template_version=ACTIONS_TEMPLATE_VERSION,
        payload=payload,
        response_schema=ActionsOut,
        max_output_tokens=1200,
    )
    return request, refs


def validated_actions(content: dict[str, object], refs: dict[str, Finding]) -> tuple[SuggestedAction, ...]:
    """Actions of an LLM answer with valid references only (each finding at most once, first action wins)."""
    try:
        answer = ActionsOut.model_validate(content)
    except ValueError:
        return ()
    used: set[str] = set()
    actions: list[SuggestedAction] = []
    for item in answer.actions:
        fingerprints = []
        for ref in item.finding_refs:
            finding = refs.get(ref.strip())
            if finding is not None and finding.fingerprint not in used:
                used.add(finding.fingerprint)
                fingerprints.append(finding.fingerprint)
        title = " ".join(item.title.split())
        if not fingerprints or not title:
            continue
        members = [f for f in refs.values() if f.fingerprint in fingerprints]
        actions.append(
            SuggestedAction(
                id=f"a{len(actions) + 1}",
                title=title[:MAX_TITLE],
                description=" ".join(item.description.split())[:MAX_DESCRIPTION],
                finding_fingerprints=tuple(fingerprints),
                effort=Effort(item.effort),
                dimension=_dominant_dimension(members),
            )
        )
        if len(actions) == MAX_ACTIONS:
            break
    return tuple(actions)


def suggest_actions(
    llm: LlmClient, findings: Sequence[Finding], rules: RuleCatalog, limit: int | None = DEFAULT_LIMIT
) -> ActionsView:
    chosen = considered(findings, limit)
    if chosen and llm.enabled:
        request, refs = actions_request(chosen)
        response = llm.complete_json(request)
        if response is not None:
            actions = validated_actions(response.content, refs)
            if actions:
                return ActionsView(
                    actions=actions,
                    findings_considered=len(chosen),
                    limit=limit,
                    provenance=Provenance.LLM,
                    model=response.model,
                )
    return ActionsView(
        actions=group_actions(chosen, rules),
        findings_considered=len(chosen),
        limit=limit,
        provenance=Provenance.TEMPLATE,
    )


def finding_action(llm: LlmClient, finding: Finding, rules: RuleCatalog) -> FindingAction:
    rule = rules.rules.get(finding.rule_id)
    fix_text = finding.fix.text if finding.fix and finding.fix.text else None
    fallback_steps = tuple(a.label for a in (finding.fix.actions if finding.fix else ()) if a.label)
    fallback = FindingAction(
        fingerprint=finding.fingerprint,
        title=(fix_text or (rule.explain.one_liner if rule else None) or finding.title)[:MAX_DESCRIPTION],
        steps=fallback_steps[:MAX_STEPS],
        provenance=Provenance.TEMPLATE,
    )
    if not llm.enabled:
        return fallback
    payload = FindingActionPayload(
        instructions=template(FINDING_ACTION_TEMPLATE),
        finding=_finding_input("F1", finding),
        summary=finding.summary,
        facts=tuple(fact.label for fact in finding.facts[:12]),
        suggested_fix=fix_text,
    )
    response = llm.complete_json(
        LlmRequest(
            purpose="finding_action",
            template_id=FINDING_ACTION_TEMPLATE,
            template_version=FINDING_ACTION_TEMPLATE_VERSION,
            payload=payload,
            response_schema=FindingActionOut,
            max_output_tokens=500,
        )
    )
    if response is None:
        return fallback
    try:
        answer = FindingActionOut.model_validate(response.content)
    except ValueError:
        return fallback
    title = " ".join(answer.title.split())
    steps = tuple(" ".join(s.split())[:MAX_DESCRIPTION] for s in answer.steps if s.strip())[:MAX_STEPS]
    if not title:
        return fallback
    return FindingAction(
        fingerprint=finding.fingerprint,
        title=title[:MAX_DESCRIPTION],
        steps=steps,
        provenance=Provenance.LLM,
        model=response.model,
    )


class ActionsViewParams(StepParams):
    limit: int = Field(default=DEFAULT_LIMIT, ge=1)
    """Findings handed to the LLM for the precomputed default (the UI can ask for another number)."""


@register_step
class ActionsViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.actions"
    module_id: ClassVar[str] = "be-23"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("findings.ranked_input",)
    provides: ClassVar[tuple[str, ...]] = ("view.actions",)
    Params: ClassVar[type[StepParams]] = ActionsViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ActionsViewParams)
        findings = ctx.inputs.get("findings.ranked_input", FindingList).findings
        view = suggest_actions(ctx.llm, findings, ctx.rules, params.limit)
        return StepResult(artifacts={"view.actions": view})
