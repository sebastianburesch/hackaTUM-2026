"""Refactoring simulator on the compact file graph (BE-22 ``simulator.payload``) [POC: ``simulate.py``].

This is a line-by-line port of ``frontend/src/features/simulator/sim.ts`` (FE-09): the browser recomputes arbitrary
selections live with the very same procedure, and the shared vectors in
``tests/fixtures/expected/simulation/simulator_vectors.json`` guarantee identical numbers in Python and TypeScript
(Abschnitt 0.5: parity tests only for the simulator and rounding). Keep both files in lockstep and bump
``ALGORITHM_VERSION`` on any change.

- Propagation cost (MacCormack et al. 2006): visibility matrix incl. the diagonal, ``Σ |reach(c)|·|c| / n²``.
- Cycles = non-trivial SCCs (Tarjan, iterative, same visiting order as the TS version).
- Module cycles = SCCs of the module graph induced by the remaining file edges.
- ``fas_candidates`` = greedy feedback arc set (Eades, Lin & Smyth 1993) per cyclic component, module-crossing
  edges first, then lighter edges (identical to ``candidates()`` in ``sim.ts``).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.domain.algorithms.fas import minimum_feedback_arc_set
from app.domain.ids import edge_id
from app.domain.models.graph import EdgeKind
from app.domain.models.measures import SimCandidate, SimMetrics, SimScenario, SimulatorPayload

ALGORITHM_VERSION = "be-22-sim-1"
MAX_CANDIDATES = 400
SCENARIO_KS: tuple[int, ...] = (10, 25, 50, 100)

Arc = tuple[int, int]


@dataclass(frozen=True)
class SimGraph:
    n: int
    edges: tuple[tuple[int, int, float], ...]
    module_of: tuple[int, ...]


@dataclass(frozen=True)
class RawCandidate:
    source: int
    target: int
    weight: float
    cross_module: bool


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


def fas_candidates(graph: SimGraph, limit: int = MAX_CANDIDATES) -> list[RawCandidate]:
    """Greedy FAS (Eades et al.) inside each cyclic component; ranked like ``candidates()`` in ``sim.ts``."""
    adj = adjacency(graph.n, graph.edges)
    weight = {(a, b): w for a, b, w in graph.edges}
    out: list[RawCandidate] = []
    for comp in scc(graph.n, adj):
        if len(comp) < 2:
            continue
        members = set(comp)
        succ = {v: {w for w in adj[v] if w in members} for v in comp}
        pred: dict[int, set[int]] = {v: set() for v in comp}
        for v, s in succ.items():
            for w in s:
                pred[w].add(v)
        left: list[int] = []
        right: list[int] = []
        remaining = set(comp)

        def drop(
            v: int,
            remaining: set[int] = remaining,
            succ: dict[int, set[int]] = succ,
            pred: dict[int, set[int]] = pred,
        ) -> None:
            remaining.discard(v)
            for w in succ[v]:
                pred[w].discard(v)
            for w in pred[v]:
                succ[w].discard(v)

        while remaining:
            changed = True
            while changed:
                changed = False
                for v in sorted(remaining):
                    if not succ[v]:
                        right.insert(0, v)
                        drop(v)
                        changed = True
                    elif not pred[v]:
                        left.append(v)
                        drop(v)
                        changed = True
            if not remaining:
                break
            best = min(remaining, key=lambda v: (-(len(succ[v]) - len(pred[v])), v))
            left.append(best)
            drop(best)
        order = {v: i for i, v in enumerate([*left, *right])}
        for v in comp:
            for w in adj[v]:
                if w not in members or order[w] > order[v]:
                    continue
                out.append(
                    RawCandidate(v, w, weight.get((v, w), 1.0), graph.module_of[v] != graph.module_of[w])
                )
    out.sort(key=lambda c: (not c.cross_module, c.weight, c.source, c.target))
    return out[:limit]


def module_candidates(graph: SimGraph, modules: Sequence[str]) -> list[RawCandidate]:
    """Module back-edges first: for every cyclic module SCC the weighted minimum FAS of the module graph
    (``domain.algorithms.fas``, cost = number of import sites); all file edges realizing a cut module edge (lightest
    first), larger knots first. Then the lightest file edge of every further module edge inside a module cycle."""
    if graph.n == 0:
        return []
    weight = {(a, b): w for a, b, w in graph.edges if a != b}
    realizing: dict[tuple[str, str], list[RawCandidate]] = {}
    for (a, b), w in sorted(weight.items()):
        ma, mb = modules[graph.module_of[a]], modules[graph.module_of[b]]
        if ma != mb:
            realizing.setdefault((ma, mb), []).append(RawCandidate(a, b, w, True))
    for files in realizing.values():
        files.sort(key=lambda c: (c.weight, c.source, c.target))
    module_edges = [(ma, mb, sum(c.weight for c in files)) for (ma, mb), files in sorted(realizing.items())]
    names = sorted(set(modules))
    index = {m: i for i, m in enumerate(names)}
    module_graph_adj = adjacency(len(names), [(index[s], index[t], w) for s, t, w in module_edges])
    knots = [c for c in scc(len(names), module_graph_adj) if len(c) > 1]
    knots.sort(key=lambda c: (-len(c), c))
    cut_part: list[RawCandidate] = []
    rest_part: list[RawCandidate] = []
    for knot in knots:
        members = {names[i] for i in knot}
        inner = [e for e in module_edges if e[0] in members and e[1] in members]
        cut = set(minimum_feedback_arc_set(members, inner))
        for source, target, _w in inner:
            files = realizing[(source, target)]
            if (source, target) in cut:
                cut_part.extend(files)
            else:
                rest_part.append(files[0])
    return cut_part + rest_part


def ranked_candidates(
    graph: SimGraph, modules: Sequence[str], limit: int = MAX_CANDIDATES
) -> list[RawCandidate]:
    """Payload candidates: module back-edges first, then the file-level FAS (``fas_candidates``); deduplicated."""
    seen: set[Arc] = set()
    result: list[RawCandidate] = []
    for cand in [*module_candidates(graph, modules), *fas_candidates(graph, limit)]:
        if (cand.source, cand.target) in seen:
            continue
        seen.add((cand.source, cand.target))
        result.append(cand)
    return result[:limit]


def build_payload(graph: SimGraph, paths: Sequence[str], modules: Sequence[str]) -> SimulatorPayload:
    cands = ranked_candidates(graph, modules)
    sim_cands = tuple(
        SimCandidate(
            source_index=c.source,
            target_index=c.target,
            weight=c.weight,
            module_pair=(modules[graph.module_of[c.source]], modules[graph.module_of[c.target]])
            if c.cross_module
            else None,
            edge_id=edge_id(EdgeKind.IMPORTS.value, f"file:{paths[c.source]}", f"file:{paths[c.target]}"),
            rank=i,
        )
        for i, c in enumerate(cands, start=1)
    )
    scenarios: list[SimScenario] = []
    for k in SCENARIO_KS:
        if k < len(cands):
            removed = frozenset((c.source, c.target) for c in cands[:k])
            scenarios.append(SimScenario(k=k, metrics=metrics(graph, removed)))
    all_removed = frozenset((c.source, c.target) for c in cands)
    scenarios.append(SimScenario(k="all", metrics=metrics(graph, all_removed)))
    return SimulatorPayload(
        candidates=sim_cands,
        baseline=metrics(graph),
        scenarios=tuple(scenarios),
        algorithm_version=ALGORITHM_VERSION,
    )
