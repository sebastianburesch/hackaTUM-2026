"""BE-08 static manifests, SBOM inventory and registry-based freshness."""

import json
import re
from collections import defaultdict

from pydantic import BaseModel, Field

from app.contracts.stages import Scope, Stage
from app.contracts.steps import REPO_ONLY
from app.domain.ids import dependency_id, file_id, repo_id
from app.domain.models.common import CoverageNote, LineSpan, SourceRef
from app.domain.models.dependencies import DependencyInventory, ManifestIndex, Package
from app.domain.models.facts import Fact
from app.domain.models.findings import FindingList
from app.domain.models.inventory import FileInventory, RepoProfile
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.report import DataSnapshotRef
from app.domain.models.views import DependenciesView, OutdatedDependency
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.services import DataUnavailable
from app.ports.tools import ToolName
from app.steps.dependencies.inventory import make_inventory, normal_name
from app.steps.dependencies.manifests import read_manifests
from app.steps.dependencies.public import SOURCES, is_public

MAJOR = re.compile(r"^v?(\d+)(?:[.]\d+){1,3}(?:[.+_-][\w.+_-]+)?$")
VERSION_SPEC = re.compile(r"^(?:==|>=|~=|=|\^|~)?\s*(v?\d+(?:[.]\d+){1,3}(?:[.+_-][\w.+_-]+)?)$")
COPYLEFT = re.compile(r"\b(?:A?GPL|LGPL|MPL|EPL|CDDL)-\d", re.IGNORECASE)


class DependencyStep(PipelineStep):
    module_id = "be-08"
    version = "1.0.0"

    def fact(self, metric: str, entity: str, value: float | int | str, label: str) -> Fact:
        return Fact.make(
            metric,
            entity,
            value,
            label,
            SourceRef(
                step_id=self.id,
                step_version=self.version,
                module_id=self.module_id,
            ),
        )


@register_step
class ParseDependencies(DependencyStep):
    id = "parse.dependencies"
    stage = Stage.PARSE
    scope = Scope.SNAPSHOT
    requires = ("inventory.files",)
    provides = ("deps.inventory",)
    analysis_kinds = REPO_ONLY
    optional = True
    tools = (ToolName.SYFT,)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        result = make_inventory(ctx, ctx.inputs.get("inventory.files", FileInventory))
        note = (
            CoverageNote(
                step_id=self.id,
                module_id=self.module_id,
                status="reduced",
                reason="Syft unavailable, inventory from direct manifest declarations",
            )
            if result.tool_version is None
            else None
        )
        return StepResult(artifacts={"deps.inventory": result}, coverage=note)


@register_step
class ParseManifests(DependencyStep):
    id = "parse.manifests"
    stage = Stage.PARSE
    scope = Scope.SNAPSHOT
    requires = ("inventory.files",)
    provides = ("deps.manifests",)
    analysis_kinds = REPO_ONLY

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        return StepResult(
            artifacts={
                "deps.manifests": read_manifests(ctx, ctx.inputs.get("inventory.files", FileInventory))
            }
        )


class PackageQuery(BaseModel):
    name: str


class OutdatedParams(StepParams):
    minimum_major_lag: int = Field(default=2, ge=1)
    max_queries: int = Field(default=60, ge=1, le=200)
    public_packages: frozenset[str] = frozenset()
    """Additional registry/package IDs already known to be public, e.g. npm:example."""


def major(version: str | None) -> int | None:
    pattern = MAJOR.fullmatch(version.strip()) if version else None
    return int(pattern[1]) if pattern else None


@register_step
class Outdated(DependencyStep):
    id = "analyze.outdated"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    requires = ("deps.manifests",)
    optional_requires = ("deps.inventory",)
    provides = ("metrics/analyze.outdated", "findings/analyze.outdated")
    optional = True
    Params = OutdatedParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, OutdatedParams)
        manifests = ctx.inputs.get("deps.manifests", ManifestIndex)
        inventory = ctx.inputs.maybe("deps.inventory", DependencyInventory)
        installed = (
            {
                (pkg.manifest_path, normal_name(pkg.name, pkg.ecosystem)): pkg.version
                for pkg in inventory.packages
                if pkg.direct and pkg.version
            }
            if inventory
            else {}
        )
        workspaces = {
            manifest.published_name.casefold() for manifest in manifests.manifests if manifest.published_name
        }
        lookup: dict[tuple[str, str], tuple[int | None, bool]] = {}
        lags = []
        missing = 0
        builder = ctx.findings.for_step(self)
        for manifest in manifests.manifests:
            ecosystem = manifest.ecosystem
            source = SOURCES.get(ecosystem)
            warnings = []
            for item in manifest.declared:
                name = normal_name(item.name, ecosystem)
                if source is None or item.scope == "indirect" or name.casefold() in workspaces:
                    continue
                if not is_public(ecosystem, name, params.public_packages):
                    missing += 1
                    continue
                raw = installed.get((manifest.path, name))
                spec = VERSION_SPEC.fullmatch((item.version_spec or "").strip())
                actual = major(raw) if raw else major(spec[1]) if spec else None
                if actual is None:
                    missing += 1
                    continue
                lookup_key = source, name
                if lookup_key not in lookup:
                    if len(lookup) >= params.max_queries:
                        missing += 1
                        continue
                    try:
                        response = ctx.data.get(source, PackageQuery(name=name))
                        document = json.loads(response.content)
                        version = document.get("latest")
                        lookup[lookup_key] = (
                            major(version) if isinstance(version, str) else None,
                            document.get("deprecated") is True,
                        )
                    except (DataUnavailable, ValueError, AttributeError):
                        lookup[lookup_key] = (None, False)
                latest, deprecated = lookup[lookup_key]
                if latest is None:
                    missing += 1
                    continue
                lag = max(0, latest - actual)
                lags.append(lag)
                if lag >= params.minimum_major_lag or deprecated:
                    warnings.append((item, lag))
            if warnings:
                ident = file_id(manifest.path)
                builder.add(
                    rule_id="DEP-001",
                    entities=(ident, *(dependency_id(ecosystem, item.name) for item, _ in warnings)),
                    anchor=manifest.path,
                    occurrences=(
                        ctx.span(manifest.path, LineSpan(start_line=item.line, end_line=item.line))
                        for item, _ in warnings
                    ),
                    facts=(
                        self.fact(
                            "major_version_lag",
                            dependency_id(ecosystem, item.name),
                            lag,
                            f"{item.name}: {lag} major versions behind",
                        )
                        for item, lag in warnings
                    ),
                )
        metrics = MetricTable(
            step_id=self.id,
            rows=(
                MetricRow(
                    metric_id="mean_major_lag",
                    entity_id=repo_id(),
                    value=sum(lags) / len(lags) if lags else None,
                ),
                MetricRow(
                    metric_id="outdated_share",
                    entity_id=repo_id(),
                    value=sum(lag > 0 for lag in lags) / len(lags) if lags else None,
                ),
            ),
        )
        note = (
            CoverageNote(
                step_id=self.id,
                module_id=self.module_id,
                status="reduced",
                reason="Registry data was unavailable or the package was outside the public lookup policy",
                details={"dependencies_with_unknown_freshness": missing},
            )
            if missing
            else None
        )
        return StepResult(metrics=metrics, findings=builder.build(), coverage=note)


@register_step
class Licenses(DependencyStep):
    id = "analyze.licenses"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    requires = ("deps.inventory",)
    optional_requires = ("repo.profile",)
    provides = ("findings/analyze.licenses",)
    optional = True

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        profile = ctx.inputs.maybe("repo.profile", RepoProfile)
        if profile is None or profile.repo_type != "library":
            return StepResult()
        inventory = ctx.inputs.get("deps.inventory", DependencyInventory)
        matches: dict[str, list[Package]] = defaultdict(list)
        for package in inventory.packages:
            if (
                package.manifest_path
                and package.manifest_line
                and any(COPYLEFT.search(license) for license in package.licenses)
            ):
                matches[package.manifest_path].append(package)
        builder = ctx.findings.for_step(self)
        for path, packages in sorted(matches.items()):
            builder.add(
                rule_id="LIC-001",
                entities=(file_id(path), *(dependency_id(item.ecosystem, item.name) for item in packages)),
                anchor=path,
                occurrences=(
                    ctx.span(
                        path, LineSpan(start_line=item.manifest_line or 1, end_line=item.manifest_line or 1)
                    )
                    for item in packages
                ),
                facts=(
                    self.fact(
                        "copyleft_license",
                        dependency_id(item.ecosystem, item.name),
                        ", ".join(item.licenses),
                        f"{item.name}: {', '.join(item.licenses)}",
                    )
                    for item in packages
                ),
            )
        return StepResult(findings=builder.build())


@register_step
class ViewDependencies(DependencyStep):
    id = "explain.view.dependencies"
    version = "1.1.0"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    requires = ("deps.inventory",)
    optional_requires = ("metrics/analyze.outdated", "findings/analyze.outdated")
    provides = ("view.dependencies",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        inventory = ctx.inputs.get("deps.inventory", DependencyInventory)
        outdated = ctx.inputs.maybe("metrics/analyze.outdated", MetricTable)
        warned = ctx.inputs.maybe("findings/analyze.outdated", FindingList)
        lagging: dict[str, OutdatedDependency] = {}
        for finding in warned.findings if warned else ():
            lag_facts = [f for f in finding.facts if f.metric_id == "major_version_lag"]
            # facts and occurrences are emitted in the same order (one per lagging dependency)
            for fact, span in zip(
                lag_facts, (*finding.occurrences, *([None] * len(lag_facts))), strict=False
            ):
                if isinstance(fact.value, int | float) and not isinstance(fact.value, bool):
                    lagging.setdefault(
                        fact.entity_id,
                        OutdatedDependency(
                            entity_id=fact.entity_id,
                            name=fact.entity_id.split(":", 2)[-1],
                            major_lag=int(fact.value),
                            manifest_path=finding.primary_span.path if finding.primary_span else None,
                            manifest_line=span.start_line if span else None,
                        ),
                    )
        view = DependenciesView(
            packages=inventory.packages,
            outdated=tuple(sorted(lagging.values(), key=lambda d: (-d.major_lag, d.name))),
            outdated_share=outdated.repo_value("outdated_share") if outdated else None,
            mean_major_lag=outdated.repo_value("mean_major_lag") if outdated else None,
            data_snapshots=tuple(
                DataSnapshotRef(
                    id=item.id,
                    source=item.source,
                    fetched_at=item.fetched_at,
                    content_hash=item.content_hash,
                )
                for item in ctx.data.used()
                if item.source in SOURCES.values()
            ),
        )
        return StepResult(artifacts={"view.dependencies": view})


STEPS: tuple[type[PipelineStep], ...] = (
    ParseDependencies,
    ParseManifests,
    Outdated,
    Licenses,
    ViewDependencies,
)
