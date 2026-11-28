"""Shared simulator test vectors (BE-22 ↔ FE-09, Abschnitt 0.5).

``tests/fixtures/expected/simulation/simulator_vectors.json`` holds graphs (``n``, ``edges``, ``moduleOf`` – the
shape of ``SimGraph`` in ``sim.ts``), edge selections and the expected ``metrics`` plus the ranked
``fas_candidates`` (= ``candidates()`` in ``sim.ts``). The TypeScript side must reproduce every number exactly.

Regenerate (only when the procedure changes, together with ``sim.ts``):
``uv run python -m tests.unit.simulation.vectors``
"""

import json
import random
from pathlib import Path
from typing import Any

from app.domain.models.visual import CompactFileGraph
from app.domain.simulation.simgraph import (
    ALGORITHM_VERSION,
    SimGraph,
    fas_candidates,
    metrics,
    ranked_candidates,
)

BACKEND = Path(__file__).resolve().parents[3]
VECTORS = BACKEND / "tests" / "fixtures" / "expected" / "simulation" / "simulator_vectors.json"
FILEGRAPHS = ("layered-java", "fullstack-backend")


def _random_graph(seed: int, n: int, m: int, modules: int) -> SimGraph:
    rng = random.Random(seed)
    edges = tuple((rng.randrange(n), rng.randrange(n), float(rng.choice((1, 1, 2, 3)))) for _ in range(m))
    return SimGraph(n=n, edges=edges, module_of=tuple(rng.randrange(modules) for _ in range(n)))


def _graphs() -> list[tuple[str, SimGraph, tuple[str, ...]]]:
    graphs: list[tuple[str, SimGraph, tuple[str, ...]]] = [
        ("sim-test-example", SimGraph(3, ((0, 1, 1.0), (1, 0, 2.0), (2, 0, 1.0)), (0, 1, 1)), ("a", "b")),
        ("empty", SimGraph(0, (), ()), ()),
        (
            "self-loop-and-duplicates",
            SimGraph(3, ((0, 0, 1.0), (0, 1, 1.0), (0, 1, 3.0), (1, 2, 1.0), (2, 0, 1.0)), (0, 0, 1)),
            ("a", "b"),
        ),
    ]
    for name in FILEGRAPHS:
        path = BACKEND / "tests" / "fixtures" / "artifacts" / name / "view.filegraph.json"
        fg = CompactFileGraph.model_validate_json(path.read_text())
        graphs.append((f"fixture:{name}", SimGraph(len(fg.paths), fg.edges, fg.module_of), fg.modules))
    for seed, (n, m, k) in enumerate(((12, 30, 3), (40, 140, 5), (90, 400, 8), (150, 600, 12)), start=1):
        graph = _random_graph(seed, n, m, k)
        graphs.append((f"random-{seed}", graph, tuple(f"m{i}" for i in range(k))))
    return graphs


def _metrics_json(graph: SimGraph, removed: list[list[int]]) -> dict[str, Any]:
    m = metrics(graph, frozenset((a, b) for a, b in removed))
    return {
        "propagationCost": m.propagation_cost,
        "largestCycleSize": m.largest_cycle_size,
        "cycleCount": m.cycle_count,
        "filesInCycles": m.files_in_cycles,
        "modulesInCycles": m.modules_in_cycles,
    }


def build_vectors() -> dict[str, Any]:
    cases = []
    for name, graph, modules in _graphs():
        fas = fas_candidates(graph)
        payload = ranked_candidates(graph, modules)
        selections: list[list[list[int]]] = [[]]
        for k in (1, 3, 10, 25):
            for cands in (fas, payload):
                sel = [[c.source, c.target] for c in cands[:k]]
                if sel and sel not in selections:
                    selections.append(sel)
        cases.append(
            {
                "name": name,
                "graph": {
                    "n": graph.n,
                    "edges": [list(e) for e in graph.edges],
                    "moduleOf": list(graph.module_of),
                },
                "fas_candidates": [
                    {
                        "rank": i,
                        "source": c.source,
                        "target": c.target,
                        "weight": c.weight,
                        "crossModule": c.cross_module,
                    }
                    for i, c in enumerate(fas, start=1)
                ],
                "selections": [{"removed": sel, "metrics": _metrics_json(graph, sel)} for sel in selections],
            }
        )
    return {"algorithm_version": ALGORITHM_VERSION, "cases": cases}


if __name__ == "__main__":
    VECTORS.write_text(json.dumps(build_vectors(), indent=1, sort_keys=True) + "\n")
