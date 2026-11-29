import itertools
import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.algorithms import community, ownership, ranks, stats, survival
from app.domain.algorithms.cognitive import CognitiveCounter

floats = st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False)


@given(st.lists(floats, min_size=1, max_size=50))
def test_percentile_ranks_in_unit_interval_and_ties_share_lower_rank(values: list[float]) -> None:
    ranks_ = stats.percentile_ranks(values)
    assert all(0 < r <= 1 for r in ranks_)
    for v, r in zip(values, ranks_, strict=True):
        assert r == stats.percentile_rank(values, v)
        assert all(r2 == r for v2, r2 in zip(values, ranks_, strict=True) if v2 == v)


def test_percentile_rank_examples() -> None:
    assert stats.percentile_ranks([10, 20, 20, 30]) == [0.25, 0.5, 0.5, 1.0]
    assert stats.percentile_ranks([]) == []
    assert stats.percentile_rank([], 1.0) is None


def test_mann_kendall_detects_trend() -> None:
    up = stats.mann_kendall([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    assert up is not None and up.trend == "increasing" and up.p < 0.05 and up.tau == 1.0
    flat = stats.mann_kendall([3, 3, 3, 3])
    assert flat is not None and flat.trend == "no_trend"
    assert stats.mann_kendall([1, 2]) is None


def test_mann_whitney_and_bootstrap_are_deterministic() -> None:
    a, b = [1, 2, 3, 4, 5], [6, 7, 8, 9, 10]
    u = stats.mann_whitney_u(a, b)
    assert u is not None and u[1] < 0.05
    assert stats.mann_whitney_u([], b) is None
    first = stats.bootstrap_median_shift(a, b, seed=7)
    assert first == stats.bootstrap_median_shift(a, b, seed=7)
    assert first is not None and first[0] == 5.0 and first[1] <= first[0] <= first[2]
    assert stats.bootstrap_median_shift([], b, seed=1) is None


def test_entropy_band_jaccard() -> None:
    assert stats.shannon_entropy([1, 1, 1, 1]) == pytest.approx(1.0)
    assert stats.shannon_entropy([5]) == 0.0
    assert stats.shannon_entropy([0, 0]) is None
    assert stats.shannon_entropy([1, 1], normalized=False) == pytest.approx(math.log(2))
    band = stats.baseline_band([10, 10, 10, 10])
    assert band is not None and band.lower == pytest.approx(9.5) and band.upper == pytest.approx(10.5)
    assert stats.baseline_band([]) is None
    assert stats.median([]) is None and stats.mad([]) is None
    assert stats.jaccard([], []) == 1.0
    assert stats.jaccard([1, 2], [2, 3]) == pytest.approx(1 / 3)


@given(
    st.lists(st.tuples(st.integers(0, 100), st.booleans()), min_size=1, max_size=40),
)
def test_kaplan_meier_is_monotone(data: list[tuple[int, bool]]) -> None:
    curve = survival.kaplan_meier([d for d, _ in data], [e for _, e in data])
    values = [p.survival for p in curve]
    assert values[0] == 1.0
    assert all(a >= b for a, b in itertools.pairwise(values))
    assert all(0.0 <= v <= 1.0 for v in values)


def test_kaplan_meier_example_and_median() -> None:
    curve = survival.kaplan_meier([1, 2, 2, 3, 4], [True, True, False, True, False])
    assert [round(p.survival, 4) for p in curve] == [1.0, 0.8, 0.6, 0.3, 0.3]
    assert survival.median_survival(curve) == 3
    assert survival.median_survival(survival.kaplan_meier([5], [False])) is None
    assert survival.restricted_share(curve, 2) == pytest.approx(0.4)
    assert survival.kaplan_meier([], [])[0].survival == 1.0
    with pytest.raises(ValueError):
        survival.kaplan_meier([1], [True, False])


def test_logrank() -> None:
    same = survival.logrank_test([1, 2, 3, 4], [True] * 4, [1, 2, 3, 4], [True] * 4)
    assert same is not None and same.chi2 == pytest.approx(0.0)
    different = survival.logrank_test([1, 1, 2, 2, 3], [True] * 5, [10, 11, 12, 13, 14], [True] * 5)
    assert different is not None and different.p < 0.05
    assert survival.logrank_test([1], [False], [2], [False]) is None


def test_community_louvain_modularity_and_agreement() -> None:
    nodes = [f"{g}{i}" for g in "ab" for i in range(4)]
    edges = [(f"{g}{i}", f"{g}{j}", 1.0) for g in "ab" for i in range(4) for j in range(i + 1, 4)]
    edges.append(("a0", "b0", 1.0))
    parts = community.louvain(nodes, edges, seed=42)
    assert parts == community.louvain(nodes, edges, seed=42)
    assert len(set(parts.values())) == 2
    q = community.modularity(nodes, edges, parts)
    assert q is not None and q > 0.3
    assert community.modularity(["x"], [], {"x": 0}) is None
    labels_a = [parts[n] for n in nodes]
    labels_b = [0 if n.startswith("a") else 1 for n in nodes]
    assert community.nmi(labels_a, labels_b) == pytest.approx(1.0)
    assert community.ami(labels_a, labels_b) == pytest.approx(1.0)
    assert community.ami([0, 0, 1, 1], [0, 1, 0, 1]) == pytest.approx(-0.5, abs=0.6)
    assert community.nmi([], []) is None and community.ami([], []) is None
    assert community.louvain([], [], seed=1) == {}


def test_cognitive_counter_logical_sequences_and_hybrid() -> None:
    counter = CognitiveCounter()
    counter.logical_sequence(["&&", "&&", "||", "&&"])
    assert counter.total == 3
    counter.enter()
    counter.hybrid()
    counter.structural()
    counter.recursion()
    counter.leave()
    assert counter.total == 3 + 1 + 2 + 1 and counter.max_nesting == 1
    with pytest.raises(ValueError):
        counter.leave()


def test_ranks_diversity_and_bundling() -> None:
    items = [
        ranks.RankItem("f1", 9, "ARCH-001", "m1", "n1"),
        ranks.RankItem("f2", 8, "ARCH-001", "m1", "n1"),
        ranks.RankItem("f3", 7, "ARCH-001", "m2", "n2"),
        ranks.RankItem("f4", 6, "CPX-001", "m1", "n3"),
        ranks.RankItem("f5", 6, "CPX-002", "m3", "n4"),
    ]
    diverse = ranks.diversify(items, n=3, max_per_rule=2, max_per_module=1)
    assert [i.key for i in diverse] == ["f1", "f3", "f5"]
    assert len(ranks.diversify(items, n=5, max_per_rule=1, max_per_module=1)) == 5
    assert [i.key for i in ranks.top_n(items, 2)] == ["f1", "f2"]
    bundles = ranks.bundle_by_node(items)
    assert bundles[0].primary == "f1" and bundles[0].bundled == ("f2",)
    assert bundles[0].priority == pytest.approx(9 * 1.1)


def test_ownership_doa_and_truck_factor() -> None:
    assert ownership.degree_of_authorship(True, 10, 0) == pytest.approx(3.293 + 1.098 + 1.64)
    assert ownership.doa_authors({"a": 6.0, "b": 5.0, "c": 3.0}) == ("a", "b")
    assert ownership.doa_authors({}) == ()
    tf = ownership.truck_factor({"f1": {"a"}, "f2": {"a"}, "f3": {"a"}, "f4": {"b"}, "f5": {"a", "b"}})
    assert tf.value == 1 and tf.removed == ("a",) and tf.orphaned_share == pytest.approx(0.6)
    exactly_half = ownership.truck_factor({"f1": {"a"}, "f2": {"a"}, "f3": {"b"}, "f4": {"a", "b"}})
    assert exactly_half.value == 2  # 50 % orphaned is not "more than 50 %"
    assert ownership.truck_factor({}).value == 0
    with pytest.raises(ValueError):
        ownership.truck_factor({"f": {"a"}}, coverage=1.5)
    with pytest.raises(ValueError):
        ownership.degree_of_authorship(False, -1, 0)
