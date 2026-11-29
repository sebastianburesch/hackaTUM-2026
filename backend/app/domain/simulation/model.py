"""Analysis model used by the simulation (BE-22).

``SimContext`` holds the immutable facts of one analysis (file graph, LOC, clones, vulnerabilities, ownership …).
``SimState`` records which measures have been applied (edges cut or inverted, violations fixed, clones removed …).
``derive`` turns (context, state) into a new ``ScoringInput`` by recomputing every affected metric from the
transformed model; it is then re-scored with the single scoring function of BE-21. Metrics that are ``None`` stay
``None`` (never 0, Abschnitt 2.5). Measures compound naturally, which the greedy planner relies on.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from app.domain.algorithms.ownership import truck_factor
from app.domain.models.analysis import Clone, ModuleKnowledge, Vulnerability
from app.domain.models.scores import ScoringInput
from app.domain.simulation.simgraph import SimGraph, metrics, module_cycle_members

Arc = tuple[int, int]

VULN_SEVERITY_WEIGHT: Mapping[str, float] = {
    "critical": 10.0,
    "high": 5.0,
    "medium": 2.0,
    "low": 1.0,
    "info": 0.0,
}
VULN_REACHABILITY_WEIGHT: Mapping[str, float] = {"declared": 0.3, "imported": 0.7, "symbol_reached": 1.0}
"""Mirror of BE-21's vulnerability exposure index weights (``heuristic:be-21``). Only the *ratio* of the removed
exposure is used, so small deviations never distort the absolute value."""

CCN_BUCKET_LOWER: tuple[int, int, int] = (11, 21, 51)
"""Lower CC bounds of the SIG categories moderate/high/very high (Heitlager et al. 2007)."""


@dataclass(frozen=True)
class SimContext:
    graph: SimGraph | None = None
    paths: tuple[str, ...] = ()
    modules: tuple[str, ...] = ()
    file_loc: Mapping[str, int] = field(default_factory=dict)
    """``file:<path>`` → code lines."""
    module_loc: Mapping[str, int] = field(default_factory=dict)
    module_files: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """``module:<name>`` → production ``file:<path>`` IDs."""
    file_module: Mapping[str, str] = field(default_factory=dict)
    test_files: frozenset[str] = frozenset()
    total_loc: int = 0
    violation_count: int = 0
    clones: Mapping[str, Clone] = field(default_factory=dict)
    vulnerabilities: tuple[Vulnerability, ...] = ()
    file_authors: Mapping[str, frozenset[str]] = field(default_factory=dict)
    """DOA authors per ``file:<path>`` (history.ownership)."""
    knowledge: Mapping[str, ModuleKnowledge] = field(default_factory=dict)
    fan_in: Mapping[str, int] = field(default_factory=dict)
    """``file:<path>`` → number of importing files."""
    entity_file: Mapping[str, str] = field(default_factory=dict)
    """Symbol/class ID → ``file:<path>``."""

    @property
    def path_index(self) -> dict[str, int]:
        return {f"file:{p}": i for i, p in enumerate(self.paths)}

    @property
    def prod_file_count(self) -> int:
        return sum(len(files) for files in self.module_files.values()) or max(
            0, len(self.paths) - len(self.test_files)
        )


@dataclass(frozen=True)
class SimState:
    removed: frozenset[Arc] = frozenset()
    """File edges that are cut (gone for cycles, propagation cost and the cross-module share)."""
    inverted: frozenset[Arc] = frozenset()
    """File edges inverted via an interface (Dependency Inversion): the import site stays, the cycle is gone."""
    fixed_violations: int = 0
    removed_clones: frozenset[str] = frozenset()
    """Clone IDs (or ``lines:instances:key`` for clones not in the index)."""
    reduced: frozenset[tuple[str, int, int]] = frozenset()
    """Functions decomposed into units with CC ≤ 10: (entity, loc, bucket index 0..2)."""
    upgraded: frozenset[str] = frozenset()
    """OSV IDs fixed by an upgrade."""
    removed_secrets: frozenset[str] = frozenset()
    shared_modules: frozenset[str] = frozenset()
    tested_files: frozenset[str] = frozenset()
    split_classes: frozenset[str] = frozenset()


def _clone_dup(key: str, ctx: SimContext) -> tuple[int, int]:
    """(duplicated lines that disappear, lines removed from the code base) for one removed clone."""
    clone = ctx.clones.get(key)
    if clone is not None:
        lines, instances = clone.lines, len(clone.instances)
    else:
        lines_s, instances_s, _ = key.split(":", 2)
        lines, instances = int(lines_s), int(instances_s)
    return lines * instances, lines * (instances - 1)


def _vuln_weight(v: Vulnerability) -> float:
    return (
        VULN_SEVERITY_WEIGHT[v.severity.value]
        * VULN_REACHABILITY_WEIGHT.get(v.reachability, 1.0)
        * (2.0 if v.kev else 1.0)
    )


def _set(metrics_: dict[str, float | None], key: str, value: float) -> None:
    if metrics_.get(key) is not None:
        metrics_[key] = round(value, 6)


def _structure(ctx: SimContext, state: SimState, out: dict[str, float | None]) -> None:
    graph = ctx.graph
    if graph is None or not (state.removed or state.inverted):
        return
    gone = state.removed | state.inverted
    before, after = metrics(graph), metrics(graph, gone)
    pc = out.get("grading.propagation_cost")
    if pc is not None and before.propagation_cost > 0:
        _set(out, "grading.propagation_cost", pc * after.propagation_cost / before.propagation_cost)
    share = out.get("grading.cycle_code_share")
    if share is not None:
        loc_of = [ctx.module_loc.get(m, 0) for m in ctx.modules]
        loc_before = sum(loc_of[m] for m in module_cycle_members(graph))
        loc_after = sum(loc_of[m] for m in module_cycle_members(graph, gone))
        if loc_before > 0:
            _set(out, "grading.cycle_code_share", share * loc_after / loc_before)
    cross_share = out.get("grading.cross_module_edge_share")
    if cross_share is not None and state.removed:
        unique = {(a, b) for a, b, _ in graph.edges if a != b}
        cross = {(a, b) for a, b in unique if graph.module_of[a] != graph.module_of[b]}
        base = len(cross) / len(unique) if unique else 0.0
        remaining = unique - state.removed
        now = len(cross - state.removed) / len(remaining) if remaining else 0.0
        if base > 0:
            _set(out, "grading.cross_module_edge_share", cross_share * now / base)


def _conformance(ctx: SimContext, state: SimState, out: dict[str, float | None]) -> None:
    value = out.get("grading.conformance")
    if value is None or state.fixed_violations <= 0 or ctx.violation_count <= 0 or value >= 1.0:
        return
    fixed = min(state.fixed_violations, ctx.violation_count)
    _set(out, "grading.conformance", min(1.0, value + fixed * (1.0 - value) / ctx.violation_count))


def _duplication(ctx: SimContext, state: SimState, out: dict[str, float | None]) -> None:
    share = out.get("grading.duplicated_line_share")
    if share is None or not state.removed_clones or ctx.total_loc <= 0:
        return
    dup, removed_lines = 0, 0
    for key in sorted(state.removed_clones):
        d, r = _clone_dup(key, ctx)
        dup += d
        removed_lines += r
    total = max(1, ctx.total_loc - removed_lines)
    _set(out, "grading.duplicated_line_share", max(0.0, share * ctx.total_loc - dup) / total)


def _complexity(ctx: SimContext, state: SimState, dists: dict[str, tuple[float, ...]]) -> None:
    if not state.reduced or ctx.total_loc <= 0:
        return
    for metric_id in sorted(dists):
        shares = list(dists[metric_id])
        if len(shares) != 3:
            continue
        for _entity, loc, bucket in sorted(state.reduced):
            moved = loc / ctx.total_loc
            # the function's own category first, then the worst non-empty one (unknown category)
            for idx in [bucket, *sorted(range(3), reverse=True)]:
                if moved <= 0:
                    break
                take = min(shares[idx], moved)
                shares[idx] -= take
                moved -= take
        dists[metric_id] = tuple(round(max(0.0, s), 6) for s in shares)


def _security(ctx: SimContext, state: SimState, out: dict[str, float | None]) -> None:
    exposure = out.get("grading.vuln_exposure")
    if exposure is not None and state.upgraded and ctx.vulnerabilities:
        total = sum(_vuln_weight(v) for v in ctx.vulnerabilities)
        fixed = sum(_vuln_weight(v) for v in ctx.vulnerabilities if v.osv_id in state.upgraded)
        if total > 0:
            _set(out, "grading.vuln_exposure", exposure * (1.0 - fixed / total))
    if state.removed_secrets:
        for key in sorted(out):
            value = out[key]
            if "secret" in key and value is not None:
                _set(out, key, max(0.0, value - len(state.removed_secrets)))


def _knowledge(ctx: SimContext, state: SimState, out: dict[str, float | None]) -> None:
    if not state.shared_modules:
        return
    loss = out.get("grading.knowledge_loss_share")
    if loss is not None and ctx.total_loc > 0:
        recovered = sum(
            (ctx.knowledge[m].knowledge_loss_share or 0.0) * ctx.module_loc.get(m, 0) / ctx.total_loc
            for m in sorted(state.shared_modules)
            if m in ctx.knowledge
        )
        _set(out, "grading.knowledge_loss_share", max(0.0, loss - recovered))
    tf = out.get("grading.truck_factor")
    if tf is not None and ctx.file_authors:
        before = truck_factor(ctx.file_authors).value
        shared_files = {f for m in state.shared_modules for f in ctx.module_files.get(m, ())}
        simulated = {
            f: authors | {f"sim:pair:{ctx.file_module.get(f, '')}"} if f in shared_files else authors
            for f, authors in ctx.file_authors.items()
        }
        after = truck_factor(simulated).value
        _set(out, "grading.truck_factor", tf + (after - before))


def _tests(ctx: SimContext, state: SimState, out: dict[str, float | None]) -> None:
    share = out.get("grading.static_reference_share")
    prod = ctx.prod_file_count
    if share is not None and state.tested_files and prod > 0:
        _set(out, "grading.static_reference_share", min(1.0, share + len(state.tested_files) / prod))


def derive(ctx: SimContext, base: ScoringInput, state: SimState) -> ScoringInput:
    """The ``ScoringInput`` of the transformed model."""
    out: dict[str, float | None] = dict(base.metrics)
    dists = dict(base.distributions)
    _structure(ctx, state, out)
    _conformance(ctx, state, out)
    _duplication(ctx, state, out)
    _complexity(ctx, state, dists)
    _security(ctx, state, out)
    _knowledge(ctx, state, out)
    _tests(ctx, state, out)
    return base.model_copy(update={"metrics": out, "distributions": dists})
