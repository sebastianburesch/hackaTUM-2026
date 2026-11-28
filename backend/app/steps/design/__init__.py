"""BE-12 cohesion, concerns, god classes, responsibilities and API types."""

from collections import defaultdict

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.ids import file_id
from app.domain.models.analysis import ClassDesign, ClassDesignTable
from app.domain.models.architecture import ArchitectureModel
from app.domain.models.common import Layer, SourceRef
from app.domain.models.facts import Fact
from app.domain.models.graph import CodeGraph, EdgeKind, EntityKind, ModulePartition
from app.domain.models.measures import MeasureAction
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.parse import FunctionComplexity, FunctionComplexityTable
from app.domain.models.syntax import Capability, SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.design.analysis import (
    IDENTIFIERS,
    class_sources,
    concern_rules,
    concerns,
    domain_names,
    method_groups,
)


class DesignStep(PipelineStep):
    module_id = "be-12"
    version = "1.0.0"
    stage = Stage.ANALYZE
    scope = Scope.HEAD

    def metrics(self, values: dict[tuple[str, str], int | float | None]) -> MetricTable:
        return MetricTable(
            step_id=self.id,
            rows=tuple(
                MetricRow(metric_id=metric, entity_id=entity, value=number)
                for (metric, entity), number in sorted(values.items())
            ),
        )

    def fact(self, metric: str, entity: str, value: int | float, label: str) -> Fact:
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


class CohesionParameters(StepParams):
    minimum_methods: int = Field(default=3, ge=2)


@register_step
class Cohesion(DesignStep):
    id = "analyze.cohesion"
    requires = ("syntax.files", "model.graph")
    provides = ("metrics/analyze.cohesion", "findings/analyze.cohesion")
    Params = CohesionParameters

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, CohesionParameters)
        syntax = ctx.inputs.get("syntax.files", SyntaxIndex)
        graph = ctx.inputs.get("model.graph", CodeGraph)
        values: dict[tuple[str, str], int | float | None] = {}
        builder = ctx.findings.for_step(self)
        for source in class_sources(syntax, graph):
            clusters, tight = method_groups(source)
            values["lcom4", source.id] = len(clusters) if source.syntax.has(Capability.FIELD_ACCESS) else None
            values["tcc", source.id] = tight
            if len(clusters) > 1 and sum(map(len, clusters)) >= params.minimum_methods:
                entries = {name for group in clusters for name in group}
                builder.add(
                    rule_id="DES-002",
                    entities=(source.id,),
                    primary_span=ctx.span(source.syntax.path, source.decl.span),
                    facts=(self.fact("lcom4", source.id, len(clusters), f"{len(clusters)} Methodengruppen"),),
                    occurrences=(
                        ctx.span(source.syntax.path, method.span)
                        for method in source.methods
                        if method.signature in entries
                    ),
                    fix_actions=(MeasureAction.split_class(source.id, clusters),),
                )
        return StepResult(metrics=self.metrics(values), findings=builder.build())


@register_step
class Concerns(DesignStep):
    id = "analyze.concerns"
    requires = ("syntax.files",)
    optional_requires = ("model.graph",)
    provides = ("metrics/analyze.concerns", "findings/analyze.concerns")

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        syntax = ctx.inputs.get("syntax.files", SyntaxIndex)
        graph = ctx.inputs.maybe("model.graph", CodeGraph)
        policy = concern_rules()
        values: dict[tuple[str, str], int | float | None] = {}
        builder = ctx.findings.for_step(self)
        for source in class_sources(syntax, graph):
            matches = concerns(source, policy)
            values["concern_count", source.id] = len(matches)
            if len(matches) >= 3:
                builder.add(
                    rule_id="DES-003",
                    entities=(source.id,),
                    primary_span=ctx.span(source.syntax.path, source.decl.span),
                    facts=(self.fact("concern_count", source.id, len(matches), ", ".join(matches)),),
                    occurrences=(
                        ctx.span(source.syntax.path, span) for spans in matches.values() for span in spans
                    ),
                )
        return StepResult(metrics=self.metrics(values), findings=builder.build())


@register_step
class GodClass(DesignStep):
    id = "analyze.god_class"
    requires = ("syntax.files", "model.graph")
    optional_requires = ("complexity.functions",)
    provides = ("metrics/analyze.god_class", "findings/analyze.god_class")

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        syntax = ctx.inputs.get("syntax.files", SyntaxIndex)
        graph = ctx.inputs.get("model.graph", CodeGraph)
        complexity = ctx.inputs.maybe("complexity.functions", FunctionComplexityTable)
        functions: dict[tuple[str, str], list[FunctionComplexity]] = defaultdict(list)
        for entry in complexity.functions if complexity else ():
            functions[entry.path, entry.name.rsplit("::", 1)[-1]].append(entry)
        values: dict[tuple[str, str], int | float | None] = {}
        builder = ctx.findings.for_step(self)
        for source in class_sources(syntax, graph):
            _, tight = method_groups(source)
            measurements = []
            body_methods = [method for method in source.methods if method.cognitive is not None]
            for method in body_methods:
                rows = [
                    row
                    for row in functions[source.syntax.path, method.name]
                    if method.span.start_line <= row.span.start_line <= method.span.end_line
                ]
                if rows:
                    measurements.append(min(rows, key=lambda row: row.span.start_line).ccn)
            weighted = sum(measurements) if measurements and len(measurements) == len(body_methods) else None
            foreign = (
                len({call for method in source.methods for call in method.foreign_calls})
                if source.syntax.has(Capability.CALLS)
                else None
            )
            # Lanza & Marinescu (2006), p. 80, thresholds cross-checked in PMD GodClassRule.
            god = (
                weighted is not None
                and weighted >= 47
                and foreign is not None
                and foreign > 5
                and tight is not None
                and tight < 1 / 3
            )
            values.update(
                {
                    ("wmc", source.id): weighted,
                    ("atfd", source.id): foreign,
                    ("is_god_class", source.id): int(god),
                }
            )
            if god and weighted is not None and foreign is not None and tight is not None:
                builder.add(
                    rule_id="DES-001",
                    entities=(source.id,),
                    primary_span=ctx.span(source.syntax.path, source.decl.span),
                    confidence=0.65,
                    candidate=True,
                    facts=(
                        self.fact("wmc", source.id, weighted, "Zyklomatische Komplexität der Methoden"),
                        self.fact("atfd", source.id, foreign, "Statisch erkannte Fremdzugriffe"),
                        self.fact("tcc", source.id, tight, "Kohäsion öffentlicher Methoden"),
                    ),
                )
        return StepResult(metrics=self.metrics(values), findings=builder.build())


@register_step
class Responsibilities(DesignStep):
    id = "analyze.responsibilities"
    requires = ("model.graph", "model.architecture", "model.modules")
    provides = ("metrics/analyze.responsibilities",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        graph = ctx.inputs.get("model.graph", CodeGraph)
        architecture = ctx.inputs.get("model.architecture", ArchitectureModel)
        partition = ctx.inputs.get("model.modules", ModulePartition)
        imports: defaultdict[tuple[str, str], float] = defaultdict(float)
        modules: dict[str, set[str]] = defaultdict(set)
        files = {f.id for f in graph.entities_of_kind(EntityKind.FILE)}
        for edge in graph.edges:
            if (
                edge.kind not in {EdgeKind.IMPORTS, EdgeKind.REFERENCES}
                or edge.source not in files
                or edge.target not in files
            ):
                continue
            if layer := architecture.file_layers.get(edge.target):
                imports[f"imports_to_{layer}", edge.source] += edge.weight
            target = partition.assignment.get(edge.target)
            if target and target != partition.assignment.get(edge.source):
                modules[edge.source].add(target)
        values: dict[tuple[str, str], int | float | None] = dict(imports)
        values.update({("foreign_modules", source): len(modules[source]) for source in files})
        return StepResult(metrics=self.metrics(values))


@register_step
class EntityLeak(DesignStep):
    id = "analyze.entity_leak"
    requires = ("syntax.files",)
    optional_requires = ("model.architecture",)
    provides = ("metrics/analyze.entity_leak", "findings/analyze.entity_leak")

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        syntax = ctx.inputs.get("syntax.files", SyntaxIndex)
        architecture = ctx.inputs.maybe("model.architecture", ArchitectureModel)
        layers = (
            {
                ident.removeprefix("file:")
                for ident, layer in architecture.file_layers.items()
                if layer in {Layer.DOMAIN, Layer.PERSISTENCE}
            }
            if architecture
            else set()
        )
        qualified, short = domain_names(syntax, layers)
        values: dict[tuple[str, str], int | float | None] = {}
        builder = ctx.findings.for_step(self)
        for file in syntax.files:
            leaks = []
            symbols: set[str] = set()
            for signature in file.signatures:
                if not signature.is_endpoint:
                    continue
                components = (*signature.parameter_types, signature.return_type or "")
                parts = {word for part in components for word in IDENTIFIERS.findall(part)}
                matched = (parts & short) | {
                    name for name in qualified if any(name in part for part in components)
                }
                if matched:
                    leaks.append(ctx.span(file.path, signature.span))
                    symbols.update(matched)
            ident = file_id(file.path)
            if file.has(Capability.SIGNATURES):
                values["entity_leak_count", ident] = len(leaks)
            if leaks:
                builder.add(
                    rule_id="ARCH-009",
                    entities=(ident,),
                    occurrences=leaks,
                    facts=(self.fact("entity_leak_count", ident, len(leaks), ", ".join(sorted(symbols))),),
                )
        return StepResult(metrics=self.metrics(values), findings=builder.build())


@register_step
class DesignClasses(DesignStep):
    id = "analyze.design_classes"
    requires = ("syntax.files",)
    optional_requires = (
        "metrics/analyze.cohesion",
        "metrics/analyze.concerns",
        "metrics/analyze.god_class",
        "metrics/analyze.responsibilities",
    )
    provides = ("design.classes",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        syntax = ctx.inputs.get("syntax.files", SyntaxIndex)
        god = ctx.inputs.maybe("metrics/analyze.god_class", MetricTable)
        responsibilities = ctx.inputs.maybe("metrics/analyze.responsibilities", MetricTable)
        values = {(row.metric_id, row.entity_id): row.value for row in god.rows} if god else {}
        responsibilities_by_file: dict[str, list[str]] = defaultdict(list)
        for row in responsibilities.rows if responsibilities else ():
            if row.value and row.metric_id.startswith("imports_to_"):
                responsibilities_by_file[row.entity_id].append(row.metric_id.removeprefix("imports_to_"))
        policy = concern_rules()
        entries = []
        for source in class_sources(syntax):
            clusters, tight = method_groups(source)
            wmc = values.get(("wmc", source.id))
            atfd = values.get(("atfd", source.id))
            entries.append(
                ClassDesign(
                    class_id=source.id,
                    file_path=source.syntax.path,
                    span=ctx.span(source.syntax.path, source.decl.span),
                    wmc=int(wmc) if wmc is not None else None,
                    atfd=int(atfd) if atfd is not None else None,
                    tcc=tight,
                    lcom4=len(clusters) if source.syntax.has(Capability.FIELD_ACCESS) else None,
                    lcom4_components=clusters,
                    concerns=concerns(source, policy),
                    responsibilities=tuple(responsibilities_by_file[file_id(source.syntax.path)]),
                    is_god_class=bool(values.get(("is_god_class", source.id))),
                )
            )
        return StepResult(artifacts={"design.classes": ClassDesignTable(classes=tuple(entries))})


STEPS: tuple[type[PipelineStep], ...] = (
    Cohesion,
    Concerns,
    GodClass,
    Responsibilities,
    EntityLeak,
    DesignClasses,
)
