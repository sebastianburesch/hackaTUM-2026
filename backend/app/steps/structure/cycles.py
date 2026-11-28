"""Find dependency cycles and concrete import cuts."""

from collections import defaultdict
from itertools import pairwise
from math import ceil

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.fas import minimum_feedback_arc_set
from app.domain.algorithms.graph import cyclic_components, fan_in_out, shortest_cycle_through
from app.domain.models.analysis import CycleSummary
from app.domain.models.graph import CodeGraph, Edge, ModulePartition
from app.domain.models.measures import MeasureAction
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import StepParams, StepResult
from app.steps.structure.projection import REPO, Level, Projection, StructureStep


def cycle_summary(projection: Projection, level: Level) -> tuple[CycleSummary, ...]:
    arcs = projection.arcs(level)
    prod = cyclic_components(projection.nodes(level, True), projection.arcs(level, True))
    runtime = [set(component) for component in prod]
    cycles = []
    total = projection.loc(set(projection.files))
    for cycle in cyclic_components(projection.nodes(level), arcs):
        members = set(cycle)
        files = members
        if level == "module" and projection.modules is not None:
            files = {file for file, module in projection.modules.assignment.items() if module in members}
        cycles.append(
            CycleSummary(
                members=cycle,
                level=level,
                is_runtime=any(group <= members for group in runtime),
                edge_count=sum(a in members and b in members for a, b, _ in arcs),
                code_share=projection.loc(files) / total if total else None,
            )
        )
    return tuple(cycles)


def instability(fan_in: float, fan_out: float) -> float:
    return fan_out / (fan_in + fan_out) if fan_in + fan_out else 0.0


@register_step
class Cycles(StructureStep):
    id = "analyze.cycles"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    requires = ("model.graph", "model.modules")
    optional_requires = ("metrics.loc", "model.architecture")
    provides = ("metrics/analyze.cycles", "findings/analyze.cycles")

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        graph = ctx.inputs.get("model.graph", CodeGraph)
        modules = ctx.inputs.get("model.modules", ModulePartition)
        projection = Projection(graph, modules)
        module_cycles = cycle_summary(projection, "module")
        file_cycles = cycle_summary(projection, "file")
        dependencies = projection.arcs("module")
        instability_by_module = {
            name: instability(*fan) for name, fan in fan_in_out(projection.module_ids, dependencies).items()
        }
        product_cycles = cyclic_components(projection.nodes("module", True), projection.arcs("module", True))
        runtime_members = {member for cycle in product_cycles for member in cycle}
        builder = ctx.findings.for_step(self)
        metrics: dict[tuple[str, str], float | int | None] = {
            ("module_cycle_count", REPO): len(module_cycles),
            ("module_cycle_count_product", REPO): len(product_cycles),
            ("largest_module_cycle", REPO): max((len(item.members) for item in module_cycles), default=0),
            ("file_cycle_count", REPO): len(file_cycles),
            ("file_cycle_count_product", REPO): len(
                cyclic_components(projection.nodes("file", True), projection.arcs("file", True))
            ),
            ("largest_file_cycle", REPO): max((len(item.members) for item in file_cycles), default=0),
        }
        for cycle in module_cycles:
            members = set(cycle.members)
            arcs = [(a, b, weight) for a, b, weight in dependencies if a in members and b in members]
            weights: defaultdict[tuple[str, str], float] = defaultdict(float)
            for a, b, weight in arcs:
                weights[a, b] += weight
            costs = {
                (a, b): weight * (1 + instability_by_module[a] - instability_by_module[b])
                for (a, b), weight in weights.items()
            }
            cut = minimum_feedback_arc_set(members, arcs, costs=costs)
            if not cut:
                continue
            selected_cuts = [edge for pair in cut for edge in projection.evidence[pair]]
            route = shortest_cycle_through(members, arcs, cut[0]) or list(cycle.members)
            route_edges = [
                max(projection.evidence[pair], key=lambda edge: (edge.product_weight, edge.weight, edge.id))
                for pair in pairwise([*route, route[0]])
            ]
            path_text = " → ".join(graph.entity_index[ident].name for ident in [*route, route[0]])
            plan = " · ".join(
                f"{graph.entity_index[a].name} → {graph.entity_index[b].name} ({weights[a, b]:g})"
                for a, b in cut
            )
            anchor = cycle.members[0]
            cut_count = sum(edge.weight for edge in selected_cuts)
            actions = tuple(MeasureAction.cut_edge(edge, plan) for edge in selected_cuts)
            metrics["cycle_member_count", anchor] = len(members)
            metrics["cut_import_count", anchor] = cut_count
            builder.add(
                rule_id="ARCH-001",
                entities=cycle.members,
                edges=(*selected_cuts, *route_edges),
                facts=(
                    self.fact(
                        "cycle_member_count", anchor, len(members), f"{len(members)} modules in the cycle"
                    ),
                    self.fact("cut_import_count", anchor, cut_count, f"{cut_count:g} Importe zu trennen"),
                    self.fact("cycle_path", anchor, path_text, path_text),
                    self.fact(
                        "product_cycle",
                        anchor,
                        cycle.is_runtime,
                        "Laufzeit-Zyklus" if cycle.is_runtime else "Kein Laufzeit-Zyklus",
                    ),
                    self.fact(
                        "runtime_cycle_members",
                        anchor,
                        len(runtime_members & members),
                        "modules in the runtime cycle",
                    ),
                ),
                fix_actions=actions,
                template_vars={
                    "n": len(members),
                    "product_cycle": cycle.is_runtime,
                    "cut_plan": plan,
                    "pair_title": (
                        " and ".join(graph.entity_index[ident].name for ident in cycle.members)
                        if len(members) == 2
                        else ""
                    ),
                },
            )

        fan = fan_in_out(projection.nodes("file"), projection.arcs("file"))
        ordered = sorted(value[0] for value in fan.values())
        threshold = max(5, ordered[ceil(len(ordered) * 0.95) - 1]) if ordered else 5
        reports = 0
        for cycle in file_cycles:
            members = set(cycle.members)
            hubs = {member for member in members if fan[member][0] >= threshold}
            if not hubs:
                continue
            candidates = [
                edge for edge in projection.file_edges if edge.source in hubs and edge.target in members
            ]
            if not candidates:
                continue
            edge = max(candidates, key=lambda item: (item.weight, item.id))
            arcs = [arc for arc in projection.arcs("file") if arc[0] in members and arc[1] in members]
            route = shortest_cycle_through(members, arcs, (edge.source, edge.target)) or []
            selected: list[Edge] = [edge]
            if 0 < len(route) <= 4:
                selected = [projection.evidence[pair][0] for pair in pairwise([*route, route[0]])]
            builder.add(
                rule_id="ARCH-002",
                entities=cycle.members,
                edges=selected,
                facts=(
                    self.fact("file_cycle_members", cycle.members[0], len(members), f"{len(members)} files"),
                ),
            )
            reports += 1
            if reports == 5:
                break
        return StepResult(metrics=self.metrics(metrics), findings=builder.build())
