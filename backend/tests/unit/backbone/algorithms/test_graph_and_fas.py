import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.algorithms import fas, graph

NODES = [f"n{i}" for i in range(7)]


@st.composite
def digraphs(draw: st.DrawFn, max_nodes: int = 7, max_edges: int = 14) -> tuple[list[str], list[graph.Edge]]:
    n = draw(st.integers(1, max_nodes))
    nodes = NODES[:n]
    pairs = draw(
        st.lists(st.tuples(st.sampled_from(nodes), st.sampled_from(nodes)), max_size=max_edges, unique=True)
    )
    weights = draw(st.lists(st.integers(1, 5), min_size=len(pairs), max_size=len(pairs)))
    return nodes, [(s, t, float(w)) for (s, t), w in zip(pairs, weights, strict=True)]


def _is_acyclic(nodes: list[str], edges: list[graph.Edge]) -> bool:
    return not graph.cyclic_components(nodes, edges)


def _cost(arcs: list[tuple[str, str]], edges: list[graph.Edge]) -> float:
    merged: dict[tuple[str, str], float] = {}
    for s, t, w in edges:
        merged[(s, t)] = merged.get((s, t), 0.0) + w
    return sum(merged[a] for a in arcs)


def brute_force_fas_cost(nodes: list[str], edges: list[graph.Edge]) -> float:
    merged: dict[tuple[str, str], float] = {}
    for s, t, w in edges:
        merged[(s, t)] = merged.get((s, t), 0.0) + w
    arcs = sorted(merged)
    best = float("inf")
    for r in range(len(arcs) + 1):
        for subset in itertools.combinations(arcs, r):
            remaining = [(s, t, merged[(s, t)]) for (s, t) in arcs if (s, t) not in subset]
            if _is_acyclic(nodes, remaining):
                best = min(best, sum(merged[a] for a in subset))
    return best


def test_scc_and_cyclic_components() -> None:
    edges = [("a", "b", 1.0), ("b", "a", 1.0), ("b", "c", 1.0), ("d", "d", 1.0)]
    assert graph.strongly_connected_components("abcd", edges) == [("a", "b"), ("c",), ("d",)]
    assert graph.cyclic_components("abcd", edges) == [("a", "b"), ("d",)]


def test_unknown_node_and_negative_weight_rejected() -> None:
    with pytest.raises(ValueError, match="unknown node"):
        graph.strongly_connected_components(["a"], [("a", "b", 1.0)])
    with pytest.raises(ValueError, match=">= 0"):
        graph.fan_in_out(["a", "b"], [("a", "b", -1.0)])


def test_propagation_cost_hand_calculation() -> None:
    # a -> b -> c : visibility (incl. self) = a:3, b:2, c:1 → 6 / 9
    assert graph.propagation_cost("abc", [("a", "b", 1.0), ("b", "c", 1.0)]) == pytest.approx(6 / 9)
    # cycle of 3: everything reaches everything → 1
    assert graph.propagation_cost("abc", [("a", "b", 1.0), ("b", "c", 1.0), ("c", "a", 1.0)]) == 1.0
    assert graph.propagation_cost([], []) == 0.0


@given(digraphs())
def test_propagation_cost_bounds(g: tuple[list[str], list[graph.Edge]]) -> None:
    nodes, edges = g
    pc = graph.propagation_cost(nodes, edges)
    assert 1 / len(nodes) - 1e-12 <= pc <= 1.0 + 1e-12


def test_fan_in_out_distinct_and_weighted() -> None:
    edges = [("a", "b", 2.0), ("a", "b", 1.0), ("a", "c", 1.0), ("c", "c", 4.0)]
    assert graph.fan_in_out("abc", edges) == {"a": (0, 2), "b": (1, 0), "c": (1, 0)}
    assert graph.fan_in_out("abc", edges, weighted=True)["b"] == (3.0, 0.0)


def test_pagerank_sums_to_one_and_is_rounded() -> None:
    ranks = graph.pagerank("abc", [("a", "b", 1.0), ("b", "c", 1.0), ("c", "a", 1.0)])
    assert sum(ranks.values()) == pytest.approx(1.0, abs=1e-5)
    assert all(round(v, 6) == v for v in ranks.values())
    assert graph.pagerank([], []) == {}


def test_longest_path_layering() -> None:
    edges = [("a", "b", 1.0), ("b", "c", 1.0), ("a", "c", 1.0), ("d", "c", 1.0)]
    assert graph.longest_path_layering("abcd", edges) == {"a": 0, "b": 1, "c": 2, "d": 0}
    with pytest.raises(ValueError, match="acyclic"):
        graph.longest_path_layering("ab", [("a", "b", 1.0), ("b", "a", 1.0)])


def test_condensation_and_shortest_cycle() -> None:
    edges = [("a", "b", 1.0), ("b", "c", 1.0), ("c", "a", 1.0), ("c", "d", 1.0)]
    comp_of, components, dag = graph.condensation("abcd", edges)
    assert components[0] == ("a", "b", "c")
    assert dag == {(comp_of["c"], comp_of["d"])}
    assert graph.shortest_cycle_through("abcd", edges, ("b", "c")) == ["b", "c", "a"]
    assert graph.shortest_cycle_through("abcd", edges, ("c", "d")) is None
    assert graph.shortest_cycle_through("a", [("a", "a", 1.0)], ("a", "a")) == ["a"]
    with pytest.raises(ValueError, match="not in graph"):
        graph.shortest_cycle_through("ab", [], ("a", "b"))


def test_fas_simple_cycle_cuts_cheapest_edge() -> None:
    edges = [("a", "b", 5.0), ("b", "a", 1.0)]
    assert fas.minimum_feedback_arc_set("ab", edges) == [("b", "a")]


def test_fas_respects_custom_costs_and_self_loops() -> None:
    edges = [("a", "b", 5.0), ("b", "a", 1.0), ("c", "c", 1.0)]
    result = fas.minimum_feedback_arc_set("abc", edges, costs={("b", "a"): 100.0})
    assert result == [("a", "b"), ("c", "c")]


@settings(max_examples=150, deadline=None)
@given(digraphs(max_nodes=5, max_edges=8))
def test_fas_is_acyclic_and_optimal_for_small_graphs(g: tuple[list[str], list[graph.Edge]]) -> None:
    nodes, edges = g
    cut = fas.minimum_feedback_arc_set(nodes, edges)
    remaining = [(s, t, w) for s, t, w in edges if (s, t) not in set(cut)]
    assert _is_acyclic(nodes, remaining)
    assert _cost(cut, edges) == pytest.approx(brute_force_fas_cost(nodes, edges))


@settings(max_examples=60, deadline=None)
@given(digraphs(max_nodes=7, max_edges=14))
def test_heuristic_path_is_acyclic_and_deterministic(g: tuple[list[str], list[graph.Edge]]) -> None:
    nodes, edges = g
    first = fas.minimum_feedback_arc_set(nodes, edges, exact_limit=0)
    second = fas.minimum_feedback_arc_set(list(reversed(nodes)), list(reversed(edges)), exact_limit=0)
    assert first == second
    remaining = [(s, t, w) for s, t, w in edges if (s, t) not in set(first)]
    assert _is_acyclic(nodes, remaining)


def test_heuristic_on_large_cycle_does_not_recurse_too_deep() -> None:
    n = 3000
    nodes = [f"f{i:05d}" for i in range(n)]
    edges = [(nodes[i], nodes[(i + 1) % n], 1.0) for i in range(n)]
    cut = fas.minimum_feedback_arc_set(nodes, edges)
    assert len(cut) == 1
