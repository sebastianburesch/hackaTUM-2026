"""``analyze.scores`` (BE-21): builds the ``ScoringInput`` from the analysis artifacts and calls the single scoring
function ``app.domain.grading.score``.

Metric sources, in order of precedence (first wins):
1. repo-level rows of all ``metrics/*`` tables (entity ``repo:``), sorted by step ID;
2. values derived from the structured artifacts (``grading.*`` metrics, see ``rules/metrics/grading.yaml``);
3. risk profiles (``complexity.profile``, entity ``repo:``) as distributions.

Missing inputs give ``None`` (never 0): the sub-rating is skipped and the dimension confidence drops.
"""

from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.grading import score, specs_from_catalog
from app.domain.ids import dependency_id, repo_id
from app.domain.models.analysis import (
    CloneIndex,
    KnowledgeSummary,
    LintSummary,
    RiskProfiles,
    StructureSummary,
    StyleProfile,
    VulnTable,
)
from app.domain.models.common import Dimension, Severity
from app.domain.models.contracts import ContractIndex
from app.domain.models.inventory import RepoProfile
from app.domain.models.metrics import MetricTable
from app.domain.models.scores import GradingConfig, ScoringInput
from app.domain.models.testing import TestSummary
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult

DEFAULT_GRADING = GradingConfig(
    weights={
        "app": {
            Dimension.MODULARITY: 0.25,
            Dimension.ANALYSABILITY: 0.2,
            Dimension.MODIFIABILITY: 0.2,
            Dimension.TESTABILITY: 0.1,
            Dimension.SECURITY: 0.15,
            Dimension.KNOWLEDGE: 0.1,
        },
        "library": {
            Dimension.MODULARITY: 0.25,
            Dimension.ANALYSABILITY: 0.2,
            Dimension.MODIFIABILITY: 0.15,
            Dimension.TESTABILITY: 0.15,
            Dimension.SECURITY: 0.15,
            Dimension.KNOWLEDGE: 0.1,
        },
    }
)
"""Mirror of ``pipeline.yaml#grading`` – steps only receive their own block (local adapter, CCR-0003)."""

SEVERITY_WEIGHT = {
    Severity.CRITICAL: 10.0,
    Severity.HIGH: 5.0,
    Severity.MEDIUM: 2.0,
    Severity.LOW: 1.0,
    Severity.INFO: 0.0,
}
REACHABILITY_WEIGHT = {"declared": 0.3, "imported": 0.7, "symbol_reached": 1.0}
"""heuristic:be-21 – vulnerability exposure index: Σ severity weight × reachability weight (× 2 for KEV)."""


class ScoresParams(StepParams):
    grading: GradingConfig = DEFAULT_GRADING
    weights_profile: str | None = None
    """Override of the weights profile; default from ``repo.profile.repo_type`` (``library`` → library)."""
    max_contributors: int = Field(default=3, ge=0)


def derived_metrics(ctx: StepContext) -> tuple[dict[str, float | None], dict[str, tuple[str, ...]]]:
    """``grading.*`` metrics computed from the structured artifacts plus their top contributors."""
    get = ctx.inputs.maybe
    values: dict[str, float | None] = {}
    contributors: dict[str, tuple[str, ...]] = {}
    structure = get("structure.summary", StructureSummary)
    if structure is not None:
        values["grading.cycle_code_share"] = structure.code_share_in_module_cycles
        values["grading.conformance"] = structure.conformance
        values["grading.propagation_cost"] = (
            structure.propagation_cost_file_product
            if structure.propagation_cost_file_product is not None
            else structure.propagation_cost_file
        )
        values["grading.cross_module_edge_share"] = structure.cross_module_edge_share
        values["grading.ami"] = structure.ami
        cycles = sorted(structure.cycles, key=lambda c: (-(c.code_share or 0.0), c.members))
        if cycles:
            contributors["grading.cycle_code_share"] = cycles[0].members
    contracts = get("contracts.index", ContractIndex)
    if contracts is not None and contracts.calls:
        values["grading.broken_contract_share"] = len(contracts.broken_calls) / len(contracts.calls)
        contributors["grading.broken_contract_share"] = tuple(sorted(contracts.broken_calls))
    lint = get("quality.lint", LintSummary)
    if lint is not None and lint.tools:
        values["grading.lint_density"] = sum(lint.density_per_kloc.values())
    style = get("quality.style", StyleProfile)
    if style is not None:
        values["grading.style_consistency"] = style.consistency
        values["grading.convention_entropy"] = style.convention_entropy
    clones = get("duplication.clones", CloneIndex)
    if clones is not None:
        values["grading.duplicated_line_share"] = clones.duplicated_line_share
        files = sorted({f"file:{s.path}" for c in clones.clones for s in c.instances})
        contributors["grading.duplicated_line_share"] = tuple(files)
    tests = get("tests.summary", TestSummary)
    if tests is not None:
        values["grading.test_ratio"] = tests.test_ratio
        values["grading.test_coevolution"] = tests.coevolution
        values["grading.static_reference_share"] = tests.static_reference_share
        if tests.imported_coverage is not None:
            values["grading.imported_line_rate"] = tests.imported_coverage.line_rate
        weakest = sorted(
            (m for m in tests.modules if m.production_lines), key=lambda m: (m.test_ratio or 0.0, m.module_id)
        )
        contributors["grading.test_ratio"] = tuple(m.module_id for m in weakest)
    vulns = get("security.vulns", VulnTable)
    if vulns is not None and vulns.data_snapshots:
        exposure = 0.0
        for v in vulns.vulnerabilities:
            exposure += (
                SEVERITY_WEIGHT[v.severity] * REACHABILITY_WEIGHT[v.reachability] * (2.0 if v.kev else 1.0)
            )
        values["grading.vuln_exposure"] = exposure
        ranked = sorted(vulns.vulnerabilities, key=lambda v: (-v.priority, v.osv_id))
        contributors["grading.vuln_exposure"] = tuple(
            dict.fromkeys(dependency_id(v.ecosystem, v.package) for v in ranked)
        )
    knowledge = get("knowledge.summary", KnowledgeSummary)
    if knowledge is not None:
        values["grading.truck_factor"] = (
            float(knowledge.truck_factor) if knowledge.truck_factor is not None else None
        )
        values["grading.knowledge_loss_share"] = knowledge.knowledge_loss_share
        values["grading.congruence"] = knowledge.congruence
        losing = sorted(
            (m for m in knowledge.modules if m.knowledge_loss_share),
            key=lambda m: (-(m.knowledge_loss_share or 0.0), m.module_id),
        )
        contributors["grading.knowledge_loss_share"] = tuple(m.module_id for m in losing)
    return values, contributors


def risk_distributions(profiles: RiskProfiles | None, repo: str) -> dict[str, tuple[float, ...]]:
    """Shares of the three upper risk categories (moderate, high, very high) per metric at repo level; surrogate
    profiles (indentation complexity) never enter the SIG rating."""
    result: dict[str, tuple[float, ...]] = {}
    for profile in profiles.profiles if profiles else ():
        if profile.entity_id != repo or profile.is_surrogate or len(profile.buckets) < 4:
            continue
        buckets = sorted(profile.buckets, key=lambda b: b.lower)
        result[profile.metric_id] = tuple(b.share for b in buckets[-3:])
    return result


@register_step
class ScoresStep(PipelineStep):
    id: ClassVar[str] = "analyze.scores"
    module_id: ClassVar[str] = "be-21"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    optional_requires: ClassVar[tuple[str, ...]] = (
        "metrics/*",
        "structure.summary",
        "complexity.profile",
        "knowledge.summary",
        "quality.lint",
        "tests.summary",
        "security.vulns",
        "repo.profile",
        "coverage.parse",
        "coverage.imports",
        "contracts.index",
        "quality.style",
        "duplication.clones",
    )
    provides: ClassVar[tuple[str, ...]] = ("scores",)
    Params: ClassVar[type[StepParams]] = ScoresParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ScoresParams)
        repo = repo_id("")
        metrics: dict[str, float | None] = {}
        for _key, table in sorted(ctx.inputs.glob("metrics/*", MetricTable).items()):
            for row in table.rows:
                if row.entity_id == repo and row.metric_id not in metrics:
                    metrics[row.metric_id] = row.value
        derived, contributors = derived_metrics(ctx)
        for metric_id, value in derived.items():
            metrics.setdefault(metric_id, value)
        profile = ctx.inputs.maybe("repo.profile", RepoProfile)
        weights_profile = params.weights_profile or (
            "library" if profile is not None and profile.repo_type == "library" else "app"
        )
        model = ScoringInput(
            metrics=dict(sorted(metrics.items())),
            distributions=risk_distributions(ctx.inputs.maybe("complexity.profile", RiskProfiles), repo),
            weights_profile=weights_profile,
            contributors={k: v[: params.max_contributors] for k, v in sorted(contributors.items()) if v},
        )
        return StepResult(
            artifacts={"scores": score(model, params.grading, specs=specs_from_catalog(ctx.rules))}
        )
