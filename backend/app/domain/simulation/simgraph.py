"""Graph metrics of the impact model on the compact file graph (BE-22) [POC: ``simulate.py``].

- Propagation cost (MacCormack et al. 2006): visibility matrix incl. the diagonal, ``Σ |reach(c)|·|c| / n²``.
- Cycles = non-trivial SCCs (Tarjan, iterative).
- Module cycles = SCCs of the module graph induced by the remaining file edges.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.domain.models.measures import SimMetrics

Arc = tuple[int, int]


@dataclass(frozen=True)
class SimGraph:
    n: int
    edges: tuple[tuple[int, int, float], ...]
    module_of: tuple[int, ...]


def adjacency(n: int, edges: Iterable[tuple[int, int, float]]) -> list[list[int]]:
    """Deduplicated, sorted successor lists without self loops (first occurrence wins, as in TS)."""
    adj: list[list[int]] = [[] for _ in range(n)]
    seen: set[Arc] = set()
    for a, b, _w in edges:
        if a == b or a < 0 or b < 0 or a >= n or b >= n or (a, b) in seen:
            continue
        seen.add((a, b))
        adj[a].append(b)
    for successors in adj:
        successors.sort()
    return adj


def scc(n: int, adj: Sequence[Sequence[int]]) -> list[list[int]]:
    """Tarjan's SCC (iterative); components (sorted members) in reverse topological order."""
    index = [-1] * n
    low = [0] * n
    on_stack = [False] * n
    stack: list[int] = []
    out: list[list[int]] = []
    counter = 0
    for root in range(n):
        if index[root] != -1:
            continue
        work: list[list[int]] = [[root, 0]]
        while work:
            frame = work[-1]
            v, i = frame
            if i == 0:
                index[v] = low[v] = counter
                counter += 1
                stack.append(v)
                on_stack[v] = True
            succ = adj[v]
            if i < len(succ):
                frame[1] = i + 1
                w = succ[i]
                if index[w] == -1:
                    work.append([w, 0])
                elif on_stack[w]:
                    low[v] = min(low[v], index[w])
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[v])
            if low[v] == index[v]:
                comp: list[int] = []
                while True:
                    w = stack.pop()
                    on_stack[w] = False
                    comp.append(w)
                    if w == v:
                        break
                out.append(sorted(comp))
    return out


def _remaining(graph: SimGraph, removed: frozenset[Arc] | set[Arc]) -> list[tuple[int, int, float]]:
    return [e for e in graph.edges if (e[0], e[1]) not in removed]


def module_cycle_members(graph: SimGraph, removed: frozenset[Arc] | set[Arc] = frozenset()) -> set[int]:
    """Module indices that lie in a module-level cycle of the remaining file edges."""
    if graph.n == 0:
        return set()
    module_count = max(0, *graph.module_of) + 1
    edges = [
        (graph.module_of[a] if 0 <= a < graph.n else -1, graph.module_of[b] if 0 <= b < graph.n else -1, w)
        for a, b, w in _remaining(graph, removed)
    ]
    return {m for comp in scc(module_count, adjacency(module_count, edges)) if len(comp) > 1 for m in comp}


def metrics(graph: SimGraph, removed: frozenset[Arc] | set[Arc] = frozenset()) -> SimMetrics:
    n = graph.n
    if n == 0:
        return SimMetrics(
            propagation_cost=0.0, largest_cycle_size=0, cycle_count=0, files_in_cycles=0, modules_in_cycles=0
        )
    adj = adjacency(n, _remaining(graph, removed))
    comps = scc(n, adj)
    comp_of = [0] * n
    for ci, comp in enumerate(comps):
        for v in comp:
            comp_of[v] = ci
    # Reachability per component (reverse topological order: successors first), as Python-int bitsets.
    reach: list[int] = [0] * len(comps)
    for ci, comp in enumerate(comps):
        bits = 0
        for v in comp:
            bits |= 1 << v
        for v in comp:
            for w in adj[v]:
                cw = comp_of[w]
                if cw != ci:
                    bits |= reach[cw]
        reach[ci] = bits
    visible = sum(reach[ci].bit_count() * len(comp) for ci, comp in enumerate(comps))
    cyclic = [c for c in comps if len(c) > 1]
    files = {v for c in cyclic for v in c}
    return SimMetrics(
        propagation_cost=visible / (n * n),
        largest_cycle_size=max((len(c) for c in cyclic), default=0),
        cycle_count=len(cyclic),
        files_in_cycles=len(files),
        modules_in_cycles=len(module_cycle_members(graph, removed)),
    )
