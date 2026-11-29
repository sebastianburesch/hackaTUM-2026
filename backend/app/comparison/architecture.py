"""Architecture diff and drift classification (BE-26).

- module edges added/removed/changed (import sites), new/resolved module cycles (member sets), new/resolved
  violations (ARCH-003/004/007/009 deltas), Δ propagation cost, Jaccard distance of the module edge sets;
- [CA: ``boundaryHistory``/``qualifiesForGrowth``] growing module edges: ≥ 8 sites in head, ≥ 5 **and** ≥ 25 %
  added, both modules present in base (else ``null``); normalized by the importing module's KLOC, its outgoing
  sites and the share of involved files; reverse direction / same cycle; separately for the broad graph and the
  product projection;
- drift class: ``erosion`` (violations, cycles or propagation cost up outside the noise band), ``refactoring``
  (significant structural change **and** conformance up resp. violations/cycles/PC down), ``restructuring``
  (significant structural change, quality within noise), ``stable``. Drift is not automatically bad.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.comparison.config import CompareConfig
from app.domain.algorithms.stats import jaccard
from app.domain.models.analysis import StructureSummary
from app.domain.models.comparison import ArchitectureDiff, DriftClass, FindingDelta, ModuleEdgeGrowth
from app.domain.models.graph import CodeGraph, EdgeKind, ModulePartition

VIOLATION_RULES = frozenset({"ARCH-003", "ARCH-004", "ARCH-007", "ARCH-009"})
ARROW = "→"


@dataclass(frozen=True)
class Side:
    """Architecture facts of one analysis."""

    module_sites: dict[tuple[str, str], float] = field(default_factory=dict)
    module_product_sites: dict[tuple[str, str], float] = field(default_factory=dict)
    file_edges: tuple[tuple[str, str], ...] = ()
    modules: frozenset[str] = frozenset()
    module_loc: dict[str, int] = field(default_factory=dict)
    module_files: dict[str, int] = field(default_factory=dict)
    assignment: dict[str, str] = field(default_factory=dict)
    structure: StructureSummary | None = None

    @property
    def cycles(self) -> set[frozenset[str]]:
        if self.structure is None:
            return set()
        return {frozenset(c.members) for c in self.structure.cycles if c.level == "module"}

    @property
    def propagation_cost(self) -> float | None:
        s = self.structure
        if s is None:
            return None
        return (
            s.propagation_cost_file_product
            if s.propagation_cost_file_product is not None
            else s.propagation_cost_file
        )


def side(
    graph: CodeGraph | None, partition: ModulePartition | None, structure: StructureSummary | None
) -> Side:
    sites: dict[tuple[str, str], float] = {}
    product: dict[tuple[str, str], float] = {}
    files: list[tuple[str, str]] = []
    for e in graph.edges if graph else ():
        if e.kind is not EdgeKind.IMPORTS:
            continue
        if e.source.startswith("module:") and e.target.startswith("module:"):
            sites[(e.source, e.target)] = e.weight
            if e.product_weight > 0:
                product[(e.source, e.target)] = e.product_weight
        elif e.source.startswith("file:") and e.target.startswith("file:"):
            files.append((e.source, e.target))
    modules = frozenset(m.id for m in partition.modules) if partition else frozenset()
    if not modules:
        modules = frozenset(m for pair in sites for m in pair)
    return Side(
        module_sites=sites,
        module_product_sites=product,
        file_edges=tuple(sorted(files)),
        modules=modules,
        module_loc={m.id: m.code_lines for m in partition.modules} if partition else {},
        module_files={m.id: m.file_count for m in partition.modules} if partition else {},
        assignment=dict(partition.assignment) if partition else {},
        structure=structure,
    )


def _name(pair: tuple[str, str]) -> str:
    return f"{pair[0]}{ARROW}{pair[1]}"


def _cycle_name(members: frozenset[str]) -> str:
    return "⇄".join(sorted(m.removeprefix("module:") for m in members))


def growing_edges(base: Side, head: Side, cfg: CompareConfig) -> tuple[ModuleEdgeGrowth, ...]:
    result: list[ModuleEdgeGrowth] = []
    projections: Sequence[
        tuple[Literal["broad", "product"], dict[tuple[str, str], float], dict[tuple[str, str], float]]
    ] = (
        ("broad", base.module_sites, head.module_sites),
        ("product", base.module_product_sites, head.module_product_sites),
    )
    for projection, b_sites, h_sites in projections:
        for (src, tgt), weight in sorted(h_sites.items()):
            head_sites = round(weight)
            if head_sites < cfg.growth_min_head_sites:
                continue
            comparable = src in base.modules and tgt in base.modules
            base_sites = round(b_sites.get((src, tgt), 0.0)) if comparable else None
            qualifies: bool | None = None
            if base_sites is not None:
                added = head_sites - base_sites
                qualifies = added >= cfg.growth_min_added_sites and (
                    base_sites == 0 or added / base_sites >= cfg.growth_min_relative
                )
            loc = head.module_loc.get(src)
            outgoing = sum(w for (s, _t), w in h_sites.items() if s == src)
            involved_src = {
                a
                for a, b in head.file_edges
                if head.assignment.get(a) == src and head.assignment.get(b) == tgt
            }
            involved_tgt = {
                b
                for a, b in head.file_edges
                if head.assignment.get(a) == src and head.assignment.get(b) == tgt
            }
            files_total = head.module_files.get(src, 0) + head.module_files.get(tgt, 0)
            result.append(
                ModuleEdgeGrowth(
                    source=src,
                    target=tgt,
                    base_sites=base_sites,
                    head_sites=head_sites,
                    growth_qualifies=qualifies,
                    sites_per_kloc=round(head_sites / (loc / 1000), 6) if loc else None,
                    outgoing_share=round(weight / outgoing, 6) if outgoing else None,
                    files_share=round((len(involved_src) + len(involved_tgt)) / files_total, 6)
                    if files_total and (involved_src or involved_tgt)
                    else None,
                    reverse_exists=(tgt, src) in h_sites,
                    same_cycle=any(src in c and tgt in c for c in head.cycles),
                    projection=projection,
                )
            )
    return tuple(result)


def classify(
    *,
    structural_change: bool,
    violations_delta: int,
    cycles_delta: int,
    pc_delta: float | None,
    pc_base: float | None,
    conformance_delta: float | None,
    cfg: CompareConfig,
) -> DriftClass:
    pc_noise = cfg.relative_noise * abs(pc_base) if pc_base else 0.0
    pc_up = pc_delta is not None and pc_delta > pc_noise
    pc_down = pc_delta is not None and pc_delta < -pc_noise
    worse = violations_delta > 0 or cycles_delta > 0 or pc_up
    better = (
        violations_delta < 0
        or cycles_delta < 0
        or pc_down
        or (conformance_delta is not None and conformance_delta > cfg.relative_noise)
    )
    if worse and not better:
        return "erosion"
    if structural_change and better and not worse:
        return "refactoring"
    if structural_change:
        return "restructuring"
    return "stable"


def diff(base: Side, head: Side, findings: Sequence[FindingDelta], cfg: CompareConfig) -> ArchitectureDiff:
    b_edges, h_edges = set(base.module_sites), set(head.module_sites)
    added = sorted(h_edges - b_edges)
    removed = sorted(b_edges - h_edges)
    changed = sorted(
        e
        for e in b_edges & h_edges
        if abs(head.module_sites[e] - base.module_sites[e]) > cfg.relative_noise * base.module_sites[e]
    )
    b_cycles, h_cycles = base.cycles, head.cycles
    new_cycles = sorted(_cycle_name(c) for c in h_cycles - b_cycles)
    resolved_cycles = sorted(_cycle_name(c) for c in b_cycles - h_cycles)
    new_violations = sorted(f.title for f in findings if f.rule_id in VIOLATION_RULES and f.status == "new")
    resolved_violations = sorted(
        f.title for f in findings if f.rule_id in VIOLATION_RULES and f.status == "resolved"
    )
    pc_b, pc_h = base.propagation_cost, head.propagation_cost
    pc_delta = round(pc_h - pc_b, 6) if pc_b is not None and pc_h is not None else None
    distance = round(1.0 - jaccard(b_edges, h_edges), 6) if (b_edges or h_edges) else None
    growth = growing_edges(base, head, cfg)
    structural_change = (
        (distance is not None and distance >= cfg.structural_change_distance)
        or any(g.growth_qualifies for g in growth)
        or base.modules != head.modules
    )
    sb, sh = base.structure, head.structure
    violations_delta = (
        (sh.violation_count - sb.violation_count)
        if sb is not None and sh is not None
        else len(new_violations) - len(resolved_violations)
    )
    conformance_delta = (
        sh.conformance - sb.conformance
        if sb is not None and sh is not None and sb.conformance is not None and sh.conformance is not None
        else None
    )
    drift = classify(
        structural_change=structural_change,
        violations_delta=violations_delta,
        cycles_delta=len(h_cycles) - len(b_cycles),
        pc_delta=pc_delta,
        pc_base=pc_b,
        conformance_delta=conformance_delta,
        cfg=cfg,
    )
    return ArchitectureDiff(
        added_edges=tuple(_name(e) for e in added),
        removed_edges=tuple(_name(e) for e in removed),
        changed_edges=tuple(_name(e) for e in changed),
        new_cycles=tuple(new_cycles),
        resolved_cycles=tuple(resolved_cycles),
        new_violations=tuple(new_violations),
        resolved_violations=tuple(resolved_violations),
        propagation_cost_delta=pc_delta,
        edge_set_jaccard_distance=distance,
        growing_edges=growth,
        drift_class=drift,
        added_modules=tuple(sorted(head.modules - base.modules)),
        removed_modules=tuple(sorted(base.modules - head.modules)),
    )
