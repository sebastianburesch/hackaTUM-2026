"""BE-10 architecture recognition, conformance findings and views."""

from collections import Counter, defaultdict

from app.contracts.stages import Scope, Stage
from app.domain.ids import path_of, repo_id
from app.domain.models.architecture import ArchitectureModel, LayerRule
from app.domain.models.common import SourceRef
from app.domain.models.facts import Fact
from app.domain.models.findings import FindingList
from app.domain.models.graph import CodeGraph, Edge, Entity, EntityKind, ModulePartition
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.timeline import TimelineSeriesSet
from app.domain.models.views import (
    ArchitectureLayersView,
    ArchitectureStyleView,
    LayerBand,
    StyleBanner,
    StylePoint,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.architecture.model import (
    DEPENDENCIES,
    ArchitectureParams,
    file_dependencies,
    make_architecture,
    structural_role,
)

ADVICE = {
    (
        "application",
        "presentation",
    ): "Move DTOs or constants into the application layer or a shared interface.",
    (
        "domain",
        "infrastructure",
    ): "Define an interface in the domain and keep the adapter in the infrastructure.",
    (
        "persistence",
        "presentation",
    ): "Connect database access and presentation through an application service.",
}


class ArchitectureStep(PipelineStep):
    module_id = "be-10"
    version = "1.0.0"
    scope = Scope.SNAPSHOT

    def source_ref(self) -> SourceRef:
        return SourceRef(step_id=self.id, step_version=self.version, module_id=self.module_id)


@register_step
class ModelArchitecture(ArchitectureStep):
    id = "model.architecture"
    stage = Stage.MODEL
    requires = ("model.graph", "model.modules")
    optional_requires = ("syntax.files", "inventory.files", "metrics.loc")
    provides = ("model.architecture",)
    Params = ArchitectureParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ArchitectureParams)
        graph = ctx.inputs.get("model.graph", CodeGraph)
        modules = ctx.inputs.get("model.modules", ModulePartition)
        return StepResult(artifacts={"model.architecture": make_architecture(ctx, graph, modules, params)})


def matches(name: str, file: Entity, role: str | None) -> bool:
    path = path_of(file.id) or ""
    if name.startswith("path:"):
        prefix = name.removeprefix("path:")
        return path == prefix or path.startswith(prefix + "/")
    if name.startswith("package:"):
        package = name.removeprefix("package:")
        return ("/" + package + "/") in ("/" + path) or path.endswith("/" + package + ".py")
    return role == name


def matching_rule(
    model: ArchitectureModel,
    source: Entity,
    target: Entity,
    same_module: bool,
    counts: Counter[tuple[str, str]],
    minimum: int,
) -> LayerRule | None:
    a = structural_role(model.style, source, model.file_layers)
    b = structural_role(model.style, target, model.file_layers)
    for rule in model.rules:
        if rule.origin == "template":
            if same_module and a == b:
                continue
            language = source.language or ""
            if a is None or b is None or min(counts[language, a], counts[language, b]) < minimum:
                continue
        if matches(rule.source, source, a) and matches(rule.target, target, b):
            return rule
    return None


@register_step
class Conformance(ArchitectureStep):
    id = "analyze.architecture_conformance"
    stage = Stage.ANALYZE
    requires = ("model.architecture", "model.graph", "model.modules")
    provides = ("metrics/analyze.architecture_conformance", "findings/analyze.architecture_conformance")
    Params = ArchitectureParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ArchitectureParams)
        model = ctx.inputs.get("model.architecture", ArchitectureModel)
        graph = ctx.inputs.get("model.graph", CodeGraph)
        modules = ctx.inputs.get("model.modules", ModulePartition)
        counts = Counter(
            (node.language or "", role)
            for node in graph.entities_of_kind(EntityKind.FILE)
            if (role := structural_role(model.style, node, model.file_layers)) is not None
        )
        groups: dict[tuple[str, str, str, str, str], list[Edge]] = defaultdict(list)
        total = 0.0
        cuts = set(model.against_dominant_direction)
        for edge in file_dependencies(graph):
            source, target = graph.entity_index[edge.source], graph.entity_index[edge.target]
            a = modules.assignment.get(edge.source, edge.source)
            b = modules.assignment.get(edge.target, edge.target)
            rule = matching_rule(model, source, target, a == b, counts, params.minimum_layer_files)
            if rule is not None:
                total += edge.weight
                if not rule.allowed:
                    groups[source.language or "", rule.source, rule.target, a, b].append(edge)
        if model.style == "derived":
            module_ids = {module.id for module in modules.modules}
            for edge in graph.edges:
                if edge.kind in DEPENDENCIES and edge.source in module_ids and edge.target in module_ids:
                    total += edge.weight
                if edge.id in cuts:
                    groups["", "derived", "derived", edge.source, edge.target].append(edge)

        builder = ctx.findings.for_step(self)
        violation_count: defaultdict[str, float] = defaultdict(float)
        for (language, source_layer, target_layer, source_module, target_module), edges in sorted(
            groups.items()
        ):
            weight = sum(edge.weight for edge in edges)
            violation_count[source_module] += weight
            regions = tuple(
                sorted(
                    {span for edge in edges for span in edge.evidence},
                    key=lambda span: (span.path, span.start_line, span.end_line),
                )
            )[:20]
            fact = Fact.make(
                "layer_violation_imports",
                source_module,
                weight,
                f"{weight:g} Importe",
                self.source_ref(),
                unit="imports",
                spans=regions,
            )
            builder.add(
                rule_id="ARCH-003",
                entities=(source_module, target_module),
                facts=(fact,),
                edges=edges[:20],
                occurrences=regions,
                anchor=f"{language}|{source_layer}|{target_layer}|{source_module}|{target_module}",
                template_vars={
                    "advice": ADVICE.get(
                        (source_layer, target_layer),
                        "Move the access to an allowed interface or invert the dependency.",
                    )
                },
            )
        violations = sum(violation_count.values())
        metrics = [
            MetricRow(
                metric_id="conformance",
                entity_id=repo_id(),
                value=max(0, 1 - violations / total) if total else None,
            ),
            MetricRow(
                metric_id="layer_violation_imports", entity_id=repo_id(), value=violations if total else None
            ),
        ]
        metrics.extend(
            MetricRow(metric_id="layer_violation_imports", entity_id=module, value=value)
            for module, value in violation_count.items()
        )
        return StepResult(
            findings=builder.build(),
            metrics=MetricTable(
                step_id=self.id, rows=tuple(sorted(metrics, key=lambda r: (r.metric_id, r.entity_id)))
            ),
        )


@register_step
class ApiBypass(ArchitectureStep):
    id = "analyze.module_api"
    stage = Stage.ANALYZE
    requires = ("model.graph", "model.modules", "model.architecture")
    optional_requires = ("syntax.files",)
    provides = ("findings/analyze.module_api",)
    Params = ArchitectureParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ArchitectureParams)
        graph = ctx.inputs.get("model.graph", CodeGraph)
        modules = ctx.inputs.get("model.modules", ModulePartition)
        model = ctx.inputs.get("model.architecture", ArchitectureModel)
        apis = {
            entry.module_id: entry for entry in model.module_apis if entry.api_share >= params.api_min_share
        }
        imports: dict[str, list[Edge]] = defaultdict(list)
        for edge in file_dependencies(graph):
            source = modules.assignment.get(edge.source)
            target = modules.assignment.get(edge.target)
            if target is None or source is None or source == target or target not in apis:
                continue
            path = path_of(edge.target) or ""
            if not any(path == prefix or path.startswith(prefix + "/") for prefix in apis[target].api_paths):
                imports[target].append(edge)
        builder = ctx.findings.for_step(self)
        for module, edges in sorted(imports.items()):
            sources = {modules.assignment[edge.source] for edge in edges}
            builder.add(
                rule_id="ARCH-007",
                entities=(module, *sorted(sources)),
                edges=edges[:20],
                anchor=module,
                template_vars={"api_paths": ", ".join(apis[module].api_paths)},
                facts=(
                    Fact.make(
                        "module_api_share",
                        module,
                        apis[module].api_share,
                        "Share via the module API",
                        self.source_ref(),
                        unit="ratio",
                    ),
                ),
            )
        return StepResult(findings=builder.build())


@register_step
class ArchitectureView(ArchitectureStep):
    id = "explain.view.architecture"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    requires = ("model.architecture",)
    optional_requires = ("model.modules", "findings.ranked_input", "timeline.series")
    provides = ("view.architecture.style", "view.architecture.layers")

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        model = ctx.inputs.get("model.architecture", ArchitectureModel)
        timeline = ctx.inputs.maybe("timeline.series", TimelineSeriesSet)
        modules = ctx.inputs.maybe("model.modules", ModulePartition)
        findings = ctx.inputs.maybe("findings.ranked_input", FindingList)
        applicable = (
            tuple(finding for finding in findings.findings if finding.rule_id == "ARCH-003")
            if findings
            else ()
        )
        by_module = modules.assignment if modules else {}
        style = ArchitectureStyleView(
            banner=StyleBanner(
                style=model.style,
                confidence=model.confidence,
                rule_source=model.rule_source,
                alternatives=tuple((candidate.style, candidate.fit) for candidate in model.alternatives),
                why=(
                    "Layering derived from the module graph (no template fits)."
                    if model.style == "derived"
                    else "Fit = conformance of the dependencies × square root of the file-role coverage."
                ),
            ),
            explicit_configs=model.explicit_configs,
            history=tuple(
                StylePoint(
                    sha=s.snapshot_sha,
                    date=s.date,
                    style=s.style,
                    confidence=s.confidence,
                    runner_up=s.alternatives[0].style if s.alternatives else None,
                    runner_up_fit=s.alternatives[0].fit if s.alternatives else None,
                )
                for s in (timeline.styles if timeline is not None else ())
            ),
        )
        bands = []
        for layer in model.layer_order:
            files = {file for file, value in model.file_layers.items() if value == layer}
            bands.append(
                LayerBand(
                    layer=layer.value,
                    modules=tuple(sorted({by_module[file] for file in files if file in by_module})),
                    file_count=len(files),
                    violations_out=sum(
                        finding.primary_span is not None and "file:" + finding.primary_span.path in files
                        for finding in applicable
                    ),
                )
            )
        if model.derived_layers and not bands:
            groups: dict[int, list[str]] = defaultdict(list)
            for entry in model.derived_layers:
                groups[entry.level].append(entry.module_id)
            bands = [
                LayerBand(
                    layer=str(level),
                    modules=tuple(sorted(ids)),
                    file_count=sum(group in ids for group in by_module.values()),
                    violations_out=0,
                )
                for level, ids in sorted(groups.items())
            ]
        layers = ArchitectureLayersView(
            layers=tuple(bands),
            violation_finding_fingerprints=tuple(f.fingerprint for f in applicable),
        )
        return StepResult(artifacts={"view.architecture.style": style, "view.architecture.layers": layers})


STEPS: tuple[type[PipelineStep], ...] = (ModelArchitecture, Conformance, ApiBypass, ArchitectureView)
