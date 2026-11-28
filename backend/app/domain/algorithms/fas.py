"""Weighted minimum feedback arc set (Abschnitt 15, BE-10/BE-11/BE-22).

- exact branch & bound per strongly connected component with ≤ ``exact_limit`` (default 20) edges
- otherwise the weighted heuristic of Eades, Lin & Smyth (1993)
- afterwards pruning: cut edges that are not needed are re-inserted, most expensive first [MVP: ``_cut_set``]
- edge costs are a parameter (default: the edge weight); ties are broken by the edge (source, target)

The returned set always makes the graph acyclic (self-loops are always part of it).
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping

from app.domain.algorithms.graph import Edge, strongly_connected_components

Arc = tuple[str, str]
EXACT_LIMIT = 20


def _merged(edges: Iterable[Edge]) -> dict[Arc, float]:
    merged: dict[Arc, float] = defaultdict(float)
    for source, target, weight in edges:
        merged[(source, target)] += weight
    return dict(merged)


def _find_cycle(nodes: list[str], arcs: set[Arc]) -> list[Arc] | None:
    """Deterministic iterative DFS cycle search (smallest node first, neighbours sorted)."""
    succ: dict[str, list[str]] = defaultdict(list)
    for s, t in sorted(arcs):
        succ[s].append(t)
    color: dict[str, int] = {}
    for root in nodes:
        if color.get(root, 0) != 0:
            continue
        path: list[str] = [root]
        on_path = {root: 0}
        iters = [iter(succ[root])]
        color[root] = 1
        while iters:
            nxt = next(iters[-1], None)
            if nxt is None:
                done = path.pop()
                on_path.pop(done)
                color[done] = 2
                iters.pop()
                continue
            state = color.get(nxt, 0)
            if state == 1:
                cycle_nodes = path[on_path[nxt] :]
                return [
                    (cycle_nodes[i], cycle_nodes[(i + 1) % len(cycle_nodes)]) for i in range(len(cycle_nodes))
                ]
            if state == 0:
                color[nxt] = 1
                on_path[nxt] = len(path)
                path.append(nxt)
                iters.append(iter(succ[nxt]))
    return None


def _is_acyclic(nodes: list[str], arcs: set[Arc]) -> bool:
    return _find_cycle(nodes, arcs) is None


def _exact(nodes: list[str], arcs: dict[Arc, float], cost: Callable[[Arc], float]) -> set[Arc]:
    best_cost = float("inf")
    best: tuple[Arc, ...] = ()
    seen: set[frozenset[Arc]] = set()

    def solve(removed: frozenset[Arc], total: float) -> None:
        nonlocal best_cost, best
        if total > best_cost or removed in seen:
            return
        seen.add(removed)
        cycle = _find_cycle(nodes, set(arcs) - removed)
        if cycle is None:
            candidate = tuple(sorted(removed))
            if total < best_cost or (total == best_cost and candidate < best):
                best_cost, best = total, candidate
            return
        for arc in sorted(cycle, key=lambda a: (cost(a), a)):
            solve(removed | {arc}, total + cost(arc))

    solve(frozenset(), 0.0)
    return set(best)


def _eades(nodes: list[str], arcs: dict[Arc, float], cost: Callable[[Arc], float]) -> set[Arc]:
    """Weighted Eades–Lin–Smyth ordering; arcs pointing backwards form the FAS."""
    remaining = set(nodes)
    out_w: dict[str, dict[str, float]] = defaultdict(dict)
    in_w: dict[str, dict[str, float]] = defaultdict(dict)
    for s, t in arcs:
        if s != t:
            out_w[s][t] = cost((s, t))
            in_w[t][s] = cost((s, t))
    left: list[str] = []
    right: list[str] = []

    def drop(node: str) -> None:
        remaining.discard(node)
        for t in list(out_w[node]):
            in_w[t].pop(node, None)
        for s in list(in_w[node]):
            out_w[s].pop(node, None)
        out_w[node].clear()
        in_w[node].clear()

    while remaining:
        changed = True
        while changed:
            changed = False
            for node in sorted(remaining):
                if not out_w[node]:
                    right.append(node)
                    drop(node)
                    changed = True
            for node in sorted(remaining):
                if not in_w[node]:
                    left.append(node)
                    drop(node)
                    changed = True
        if remaining:
            node = max(sorted(remaining), key=lambda n: sum(out_w[n].values()) - sum(in_w[n].values()))
            left.append(node)
            drop(node)
    order = left + list(reversed(right))
    position = {n: i for i, n in enumerate(order)}
    return {(s, t) for (s, t) in arcs if s == t or position[s] >= position[t]}


def _prune(nodes: list[str], arcs: dict[Arc, float], cut: set[Arc], cost: Callable[[Arc], float]) -> set[Arc]:
    kept = set(arcs) - cut
    result = set(cut)
    for arc in sorted(cut, key=lambda a: (-cost(a), a)):
        if arc[0] == arc[1]:
            continue
        if _is_acyclic(nodes, kept | {arc}):
            kept.add(arc)
            result.discard(arc)
    return result


def minimum_feedback_arc_set(
    nodes: Iterable[str],
    edges: Iterable[Edge],
    *,
    costs: Mapping[Arc, float] | None = None,
    exact_limit: int = EXACT_LIMIT,
) -> list[Arc]:
    """Arcs to cut (sorted) so that the graph becomes acyclic, with minimal (≤ exact_limit) or near-minimal
    total cost. ``costs`` overrides the per-arc cost (default: merged edge weight)."""
    edge_list = list(edges)
    arcs = _merged(edge_list)
    node_list = sorted(set(nodes))

    def cost(arc: Arc) -> float:
        return costs[arc] if costs is not None and arc in costs else arcs[arc]

    result: set[Arc] = {arc for arc in arcs if arc[0] == arc[1]}
    for component in strongly_connected_components(node_list, edge_list):
        if len(component) < 2:
            continue
        members = set(component)
        sub = {
            arc: w for arc, w in arcs.items() if arc[0] in members and arc[1] in members and arc[0] != arc[1]
        }
        comp_nodes = list(component)
        cut = _exact(comp_nodes, sub, cost) if len(sub) <= exact_limit else _eades(comp_nodes, sub, cost)
        result |= _prune(comp_nodes, sub, cut, cost)
    return sorted(result)


def feedback_cost(
    arcs: Iterable[Arc], edges: Iterable[Edge], costs: Mapping[Arc, float] | None = None
) -> float:
    merged = _merged(edges)
    return sum(costs[a] if costs is not None and a in costs else merged[a] for a in arcs)
