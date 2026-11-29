"""Risk profiles and grouped complexity findings."""

from collections import defaultdict
from dataclasses import dataclass

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.ids import file_id, repo_id
from app.domain.models.analysis import RiskBucket, RiskProfile, RiskProfiles
from app.domain.models.common import LineSpan, SourceRef, Tier
from app.domain.models.facts import Fact
from app.domain.models.graph import ModulePartition
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.parse import FunctionComplexityTable, LocTable, UniversalIndex
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult

# Heitlager, Kuipers, Visser (2007), table of unit complexity risk categories.
RANGES: dict[str, tuple[int, int, int]] = {
    "unit_complexity": (10, 20, 50),
    "unit_size": (20, 50, 100),
    "cognitive_complexity": (5, 15, 30),
    "indent_complexity": (10, 25, 50),
}


class ComplexityStep(PipelineStep):
    module_id = "be-13"
    version = "1.0.0"
    stage = Stage.ANALYZE

    def metrics(self, values: dict[tuple[str, str], float | int | None]) -> MetricTable:
        return MetricTable(
            step_id=self.id,
            rows=tuple(
                MetricRow(metric_id=key, entity_id=ident, value=value)
                for (key, ident), value in sorted(values.items())
            ),
        )

    def fact(self, metric: str, ident: str, value: float | int | str, label: str) -> Fact:
        return Fact.make(
            metric,
            ident,
            value,
            label,
            SourceRef(
                step_id=self.id,
                step_version=self.version,
                module_id=self.module_id,
            ),
        )


def risk_profile(metric: str, entity: str, values: list[tuple[int, int]]) -> RiskProfile:
    limits = RANGES[metric]
    lower_bounds = (1 if metric in {"unit_complexity", "unit_size"} else 0, *(limit + 1 for limit in limits))
    counts = [0, 0, 0, 0]
    for measurement, lines in values:
        index = sum(measurement > limit for limit in limits)
        counts[index] += lines
    total = sum(counts)
    buckets = tuple(
        RiskBucket(
            label=f"{low}-{high}" if high is not None else f">{limits[-1]}",
            lower=low,
            upper=high,
            code_lines=code,
            share=code / total if total else 0,
        )
        for low, high, code in zip(lower_bounds, (*limits, None), counts, strict=True)
    )
    return RiskProfile(
        metric_id=metric, entity_id=entity, buckets=buckets, is_surrogate=metric == "indent_complexity"
    )


@register_step
class Profile(ComplexityStep):
    id = "analyze.complexity_profile"
    version = "2.0.0"
    scope = Scope.SNAPSHOT
    requires = ("complexity.functions",)
    optional_requires = ("syntax.files", "universal.files", "metrics.loc", "model.modules")
    provides = ("complexity.profile", "metrics/analyze.complexity_profile")

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        complexity = ctx.inputs.get("complexity.functions", FunctionComplexityTable)
        syntax = ctx.inputs.maybe("syntax.files", SyntaxIndex)
        universal = ctx.inputs.maybe("universal.files", UniversalIndex)
        loc = ctx.inputs.maybe("metrics.loc", LocTable)
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        module_of = partition.assignment if partition else {}
        measurements: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)

        def add(metric: str, path: str, value: int, lines: int) -> None:
            measurements[metric, repo_id()].append((value, lines))
            if module := module_of.get(file_id(path)):
                measurements[metric, module].append((value, lines))

        lengths = {(row.path, row.name, row.span.start_line): row.nloc for row in complexity.functions}
        for function in complexity.functions:
            add("unit_complexity", function.path, function.ccn, function.nloc)
            add("unit_size", function.path, function.nloc, function.nloc)
        files = syntax.by_path() if syntax else {}
        for file in files.values():
            for func in file.functions:
                if func.cognitive is not None:
                    lines = lengths.get(
                        (file.path, func.name, func.span.start_line),
                        func.span.end_line - func.span.start_line + 1,
                    )
                    add("cognitive_complexity", file.path, func.cognitive, lines)
        code = loc.code_lines() if loc else {}
        covered = {function.path for function in complexity.functions}
        for measured in universal.files if universal else ():
            typed = files.get(measured.path)
            if (typed and typed.tier is Tier.UNIVERSAL) or (typed is None and measured.path not in covered):
                add(
                    "indent_complexity",
                    measured.path,
                    measured.indent_complexity_sum,
                    code.get(measured.path, 1),
                )
        profiles = tuple(
            risk_profile(metric, entity, values) for (metric, entity), values in sorted(measurements.items())
        )
        metrics: dict[tuple[str, str], float | int | None] = {
            (f"{item.metric_id}_high_risk_share", item.entity_id): sum(
                bucket.share for bucket in item.buckets[2:]
            )
            for item in profiles
        }
        # mean cognitive complexity per function (repo and modules), the overview's complexity trend
        for (metric, entity), values in measurements.items():
            if metric == "cognitive_complexity" and values:
                metrics["cognitive_complexity_mean", entity] = sum(v for v, _ in values) / len(values)
        return StepResult(
            artifacts={"complexity.profile": RiskProfiles(profiles=profiles)}, metrics=self.metrics(metrics)
        )


class Limits(StepParams):
    cyclomatic: int = Field(default=20, ge=1)
    cognitive: int = Field(default=15, ge=1)
    lines: int = Field(default=80, ge=1)
    parameters: int = Field(default=6, ge=1)


@dataclass(frozen=True)
class Offender:
    rule: str
    metric: str
    value: int
    name: str
    span: LineSpan


@register_step
class ComplexityFindings(ComplexityStep):
    id = "analyze.complexity_findings"
    scope = Scope.HEAD
    requires = ("complexity.functions",)
    optional_requires = ("syntax.files", "model.modules")
    provides = ("findings/analyze.complexity_findings",)
    Params = Limits

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, Limits)
        complexity = ctx.inputs.get("complexity.functions", FunctionComplexityTable)
        syntax = ctx.inputs.maybe("syntax.files", SyntaxIndex)
        offenders: dict[str, list[Offender]] = defaultdict(list)
        for function in complexity.functions:
            if function.ccn > params.cyclomatic:
                offenders[function.path].append(
                    Offender("CPX-001", "ccn", function.ccn, function.name, function.span)
                )
            if function.nloc > params.lines or function.parameters > params.parameters:
                metric, value = (
                    ("unit_nloc", function.nloc)
                    if function.nloc > params.lines
                    else ("parameter_count", function.parameters)
                )
                offenders[function.path].append(
                    Offender("CPX-003", metric, value, function.name, function.span)
                )
        if syntax:
            for file in syntax.files:
                for method in file.functions:
                    if method.cognitive is not None and method.cognitive > params.cognitive:
                        offenders[file.path].append(
                            Offender(
                                "CPX-002", "cognitive_complexity", method.cognitive, method.name, method.span
                            )
                        )
        builder = ctx.findings.for_step(self)
        for path, items in sorted(offenders.items()):
            items.sort(key=lambda item: (item.rule, -item.value, item.span.start_line, item.name))
            top = items[0]
            ident = file_id(path)
            facts: dict[str, Offender] = {}
            for item in items:
                previous = facts.get(item.metric)
                if previous is None or item.value > previous.value:
                    facts[item.metric] = item
            builder.add(
                rule_id=top.rule,
                entities=(ident,),
                primary_span=ctx.span(path, top.span),
                occurrences=(ctx.span(path, item.span) for item in items),
                facts=(
                    self.fact(item.metric, ident, item.value, f"{item.name}: {item.value}")
                    for item in facts.values()
                ),
            )
        return StepResult(findings=builder.build())
