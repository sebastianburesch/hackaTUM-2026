"""BE-18 · Security (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 24): vulnerable dependencies with
reachability and priority, SAST (opengrep), secrets in the history (gitleaks) and Docker/IaC configuration (trivy).
Defensive, static only: no analysed code is executed and no secret is ever verified or stored in plaintext."""

from app.contracts.stages import Scope, Stage
from app.domain.models.analysis import VulnTable
from app.domain.models.findings import Finding, FindingList
from app.domain.models.report import DataSnapshotRef
from app.domain.models.views import FindingCardData, SecurityView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.security._common import SecurityStep
from app.steps.security.config import SecurityConfig
from app.steps.security.deps import SecurityDeps
from app.steps.security.sast import SecuritySast
from app.steps.security.secrets import SecuritySecrets

MAX_CARDS = 25


def card(finding: Finding, rank: int) -> FindingCardData:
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


@register_step
class SecurityViewStep(SecurityStep):
    id = "explain.view.security"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    requires = ("security.vulns",)
    optional_requires = ("findings.ranked_input",)
    provides = ("view.security",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        vulns = ctx.inputs.get("security.vulns", VulnTable)
        ranked = ctx.inputs.maybe("findings.ranked_input", FindingList)
        ordered = sorted(ranked.findings, key=lambda f: (-f.priority, f.fingerprint)) if ranked else []
        rank = {f.fingerprint: index for index, f in enumerate(ordered, start=1)}

        def cards(rule_id: str) -> tuple[FindingCardData, ...]:
            return tuple(card(f, rank[f.fingerprint]) for f in ordered if f.rule_id == rule_id)[:MAX_CARDS]

        used = set(vulns.data_snapshots)
        view = SecurityView(
            vulnerabilities=vulns.vulnerabilities,
            secrets=cards("SEC-003"),
            sast=cards("SEC-004"),
            config=cards("SEC-005"),
            data_snapshots=tuple(
                DataSnapshotRef(
                    id=s.id, source=s.source, fetched_at=s.fetched_at, content_hash=s.content_hash
                )
                for s in ctx.data.used()
                if s.id in used
            ),
            coverage_notes=vulns.coverage_notes,
        )
        return StepResult(artifacts={"view.security": view})


STEPS: tuple[type[PipelineStep], ...] = (
    SecurityDeps,
    SecuritySast,
    SecuritySecrets,
    SecurityConfig,
    SecurityViewStep,
)
