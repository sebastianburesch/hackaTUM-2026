"""Graph algorithms shared by several modules (Abschnitt 15): SCC, condensation, transitive closure via
bitsets, propagation cost (MacCormack et al. 2006), fan-in/out, PageRank, longest-path layering,
reachability counts.

All functions take plain node lists and weighted edge lists and return deterministically ordered results.
Parallel edges are merged (weights summed); self-loops are kept where they matter (cycles).
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence

import networkx as nx

from app.domain.canonical import round_half_up

Edge = tuple[str, str, float]


def _adjacency(nodes: Iterable[str], edges: Iterable[Edge]) -> tuple[list[str], dict[str, dict[str, float]]]:
    ordered = sorted(set(nodes))
    known = set(ordered)
    adjacency: dict[str, dict[str, float]] = {n: {} for n in ordered}
    for source, target, weight in edges:
        if source not in known or target not in known:
            raise ValueError(f"edge ({source!r}, {target!r}) references unknown node")
        if weight < 0:
            raise ValueError("edge weights must be >= 0")
        adjacency[source][target] = adjacency[source].get(target, 0.0) + weight
    return ordered, adjacency


def to_networkx(nodes: Iterable[str], edges: Iterable[Edge]) -> "nx.DiGraph[str]":
    ordered, adjacency = _adjacency(nodes, edges)
    graph: nx.DiGraph[str] = nx.DiGraph()
    graph.add_nodes_from(ordered)
    for source in ordered:
        for target in sorted(adjacency[source]):
            graph.add_edge(source, target, weight=adjacency[source][target])
    return graph


def strongly_connected_components(nodes: Iterable[str], edges: Iterable[Edge]) -> list[tuple[str, ...]]:
    """All SCCs (Tarjan via networkx); members sorted, components sorted by (-size, first member)."""
    graph = to_networkx(nodes, edges)
    components = [tuple(sorted(c)) for c in nx.strongly_connected_components(graph)]
    return sorted(components, key=lambda c: (-len(c), c))


def cyclic_components(nodes: Iterable[str], edges: Iterable[Edge]) -> list[tuple[str, ...]]:
    """SCCs that contain a cycle: size > 1, or a single node with a self-loop."""
    edge_list = list(edges)
    self_loops = {s for s, t, _ in edge_list if s == t}
    return [c for c in strongly_connected_components(nodes, edge_list) if len(c) > 1 or c[0] in self_loops]


def condensation(
    nodes: Iterable[str], edges: Iterable[Edge]
) -> tuple[dict[str, int], list[tuple[str, ...]], set[tuple[int, int]]]:
    """(node → component index, components, DAG edges between components). Component indices follow the
    order of :func:`strongly_connected_components`."""
    edge_list = list(edges)
    components = strongly_connected_components(nodes, edge_list)
    comp_of = {node: i for i, comp in enumerate(components) for node in comp}
    dag = {(comp_of[s], comp_of[t]) for s, t, _ in edge_list if comp_of[s] != comp_of[t]}
    return comp_of, components, dag


def transitive_closure_bitsets(nodes: Iterable[str], edges: Iterable[Edge]) -> tuple[list[str], list[int]]:
    """Reachability including self as Python-int bitsets over the sorted node list.

    Computed on the condensation in reverse topological order, so it is O(V·E/64) in practice."""
    edge_list = list(edges)
    ordered = sorted(set(nodes))
    index = {n: i for i, n in enumerate(ordered)}
    comp_of, components, dag = condensation(ordered, edge_list)
    comp_graph: nx.DiGraph[int] = nx.DiGraph()
    comp_graph.add_nodes_from(range(len(components)))
    comp_graph.add_edges_from(sorted(dag))
    comp_bits = [0] * len(components)
    for comp_index, comp in enumerate(components):
        for node in comp:
            comp_bits[comp_index] |= 1 << index[node]
    reach = [0] * len(components)
    for comp_index in reversed(list(nx.lexicographical_topological_sort(comp_graph))):
        bits = comp_bits[comp_index]
        for successor in comp_graph.successors(comp_index):
            bits |= reach[successor]
        reach[comp_index] = bits
    return ordered, [reach[comp_of[n]] for n in ordered]


def propagation_cost(nodes: Iterable[str], edges: Iterable[Edge]) -> float:
    """Share of node pairs (including self) that depend on each other transitively:
    ``PC = Σ V / N²`` with the visibility matrix V including the diagonal (MacCormack et al. 2006).
    ``PC ∈ [1/N, 1]`` for N > 0; ``0.0`` for the empty graph."""
    ordered, reach = transitive_closure_bitsets(nodes, edges)
    n = len(ordered)
    if n == 0:
        return 0.0
    return sum(bits.bit_count() for bits in reach) / (n * n)


def fan_in_out(
    nodes: Iterable[str], edges: Iterable[Edge], *, weighted: bool = False
) -> dict[str, tuple[float, float]]:
    """Node → (fan-in, fan-out); distinct neighbours (self-loops ignored) or summed weights."""
    ordered, adjacency = _adjacency(nodes, edges)
    fan_in: dict[str, float] = defaultdict(float)
    fan_out: dict[str, float] = defaultdict(float)
    for source in ordered:
        for target, weight in adjacency[source].items():
            if source == target:
                continue
            fan_out[source] += weight if weighted else 1.0
            fan_in[target] += weight if weighted else 1.0
    return {n: (fan_in[n], fan_out[n]) for n in ordered}


def pagerank(nodes: Iterable[str], edges: Iterable[Edge], alpha: float = 0.85) -> dict[str, float]:
    """Weighted PageRank (power iteration, tol 1e-12), rounded to 6 decimals for determinism."""
    graph = to_networkx(nodes, edges)
    if graph.number_of_nodes() == 0:
        return {}
    ranks = nx.pagerank(graph, alpha=alpha, weight="weight", tol=1e-12, max_iter=1000)
    return {n: round_half_up(ranks[n]) for n in sorted(ranks)}


def longest_path_layering(nodes: Iterable[str], edges: Iterable[Edge]) -> dict[str, int]:
    """Layer = length of the longest path from any source (sources are layer 0). Requires a DAG."""
    graph = to_networkx(nodes, edges)
    graph.remove_edges_from(list(nx.selfloop_edges(graph)))
    if not nx.is_directed_acyclic_graph(graph):
        raise ValueError("longest-path layering requires an acyclic graph (cut the feedback arc set first)")
    layer: dict[str, int] = {}
    for node in nx.lexicographical_topological_sort(graph):
        preds = list(graph.predecessors(node))
        layer[node] = 1 + max(layer[p] for p in preds) if preds else 0
    return {n: layer[n] for n in sorted(layer)}


def reachability_counts(nodes: Iterable[str], edges: Iterable[Edge]) -> dict[str, tuple[int, int]]:
    """Node → (number of nodes that reach it, number of nodes it reaches), both excluding itself [POC]."""
    ordered, reach = transitive_closure_bitsets(nodes, edges)
    outgoing = {n: reach[i].bit_count() - 1 for i, n in enumerate(ordered)}
    incoming = dict.fromkeys(ordered, 0)
    for i, _source in enumerate(ordered):
        bits = reach[i] & ~(1 << i)
        while bits:
            low = bits & -bits
            incoming[ordered[low.bit_length() - 1]] += 1
            bits ^= low
    return {n: (incoming[n], outgoing[n]) for n in ordered}


def is_acyclic(nodes: Iterable[str], edges: Sequence[Edge]) -> bool:
    return not cyclic_components(nodes, edges)


def shortest_cycle_through(
    nodes: Iterable[str], edges: Iterable[Edge], start_edge: tuple[str, str]
) -> list[str] | None:
    """Shortest cycle that begins with ``start_edge`` (BFS from its target back to its source); the node list
    starts at the source of ``start_edge`` [CA: ``cycleFrom``]. ``None`` if the edge is not on a cycle."""
    graph = to_networkx(nodes, edges)
    source, target = start_edge
    if not graph.has_edge(source, target):
        raise ValueError(f"edge {start_edge} not in graph")
    if source == target:
        return [source]
    try:
        path = nx.shortest_path(graph, target, source)
    except nx.NetworkXNoPath:
        return None
    return [source, *path[:-1]]
