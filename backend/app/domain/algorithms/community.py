"""Community detection and partition agreement (Abschnitt 15, BE-09/BE-11):
Louvain (Blondel et al. 2008, seeded), modularity Q (Newman & Girvan 2004), NMI and AMI (Vinh et al. 2010).
"""

import math
from collections import Counter
from collections.abc import Hashable, Iterable, Mapping, Sequence

import networkx as nx

UndirectedEdge = tuple[str, str, float]


def _undirected(nodes: Iterable[str], edges: Iterable[UndirectedEdge]) -> "nx.Graph[str]":
    graph: nx.Graph[str] = nx.Graph()
    graph.add_nodes_from(sorted(set(nodes)))
    merged: dict[tuple[str, str], float] = {}
    for a, b, weight in edges:
        if a == b:
            continue
        key = (a, b) if a < b else (b, a)
        merged[key] = merged.get(key, 0.0) + weight
    for (a, b), weight in sorted(merged.items()):
        graph.add_edge(a, b, weight=weight)
    return graph


def louvain(
    nodes: Iterable[str], edges: Iterable[UndirectedEdge], seed: int, resolution: float = 1.0
) -> dict[str, int]:
    """Node → community index. Communities are numbered by their smallest member (deterministic)."""
    graph = _undirected(nodes, edges)
    if graph.number_of_nodes() == 0:
        return {}
    communities = nx.community.louvain_communities(graph, weight="weight", resolution=resolution, seed=seed)
    ordered = sorted((sorted(c) for c in communities), key=lambda c: c[0])
    return {node: index for index, members in enumerate(ordered) for node in members}


def modularity(
    nodes: Iterable[str], edges: Iterable[UndirectedEdge], partition: Mapping[str, Hashable]
) -> float | None:
    """Newman–Girvan modularity Q of ``partition`` on the undirected weighted graph; ``None`` without edges."""
    graph = _undirected(nodes, edges)
    if graph.number_of_edges() == 0:
        return None
    groups: dict[Hashable, set[str]] = {}
    for node in graph.nodes:
        groups.setdefault(partition.get(node, ("__unassigned__", node)), set()).add(node)
    return float(nx.community.modularity(graph, list(groups.values()), weight="weight"))


def _entropy(counts: Iterable[int], n: int) -> float:
    return -sum((c / n) * math.log(c / n) for c in counts if c)


def _contingency(
    a: Sequence[Hashable], b: Sequence[Hashable]
) -> tuple[Counter[Hashable], Counter[Hashable], Counter[tuple[Hashable, Hashable]]]:
    if len(a) != len(b):
        raise ValueError("label sequences must have the same length")
    return Counter(a), Counter(b), Counter(zip(a, b, strict=True))


def mutual_information(a: Sequence[Hashable], b: Sequence[Hashable]) -> float:
    n = len(a)
    if n == 0:
        return 0.0
    ca, cb, joint = _contingency(a, b)
    return sum((nij / n) * math.log(n * nij / (ca[i] * cb[j])) for (i, j), nij in joint.items())


def nmi(a: Sequence[Hashable], b: Sequence[Hashable]) -> float | None:
    """Normalized mutual information (arithmetic mean normalization). ``None`` for empty input."""
    n = len(a)
    if n == 0:
        return None
    ca, cb, _ = _contingency(a, b)
    ha, hb = _entropy(ca.values(), n), _entropy(cb.values(), n)
    if ha == 0.0 and hb == 0.0:
        return 1.0
    denominator = (ha + hb) / 2
    return mutual_information(a, b) / denominator if denominator > 0 else 0.0


def _expected_mutual_information(ca: Sequence[int], cb: Sequence[int], n: int) -> float:
    """EMI under the hypergeometric model of randomness (Vinh, Epps & Bailey 2010)."""
    lg = math.lgamma
    emi = 0.0
    for ai in ca:
        for bj in cb:
            start = max(1, ai + bj - n)
            end = min(ai, bj)
            for nij in range(start, end + 1):
                term1 = (nij / n) * math.log(n * nij / (ai * bj))
                log_term2 = (
                    lg(ai + 1)
                    + lg(bj + 1)
                    + lg(n - ai + 1)
                    + lg(n - bj + 1)
                    - lg(n + 1)
                    - lg(nij + 1)
                    - lg(ai - nij + 1)
                    - lg(bj - nij + 1)
                    - lg(n - ai - bj + nij + 1)
                )
                emi += term1 * math.exp(log_term2)
    return emi


def ami(a: Sequence[Hashable], b: Sequence[Hashable]) -> float | None:
    """Adjusted mutual information (arithmetic normalization). ``None`` for empty input; 1.0 for two identical
    trivial partitions."""
    n = len(a)
    if n == 0:
        return None
    ca, cb, _ = _contingency(a, b)
    if len(ca) == len(cb) == 1 or (len(ca) == len(cb) == n):
        return 1.0
    mi = mutual_information(a, b)
    emi = _expected_mutual_information(sorted(ca.values()), sorted(cb.values()), n)
    ha, hb = _entropy(ca.values(), n), _entropy(cb.values(), n)
    denominator = (ha + hb) / 2 - emi
    if abs(denominator) < 1e-15:
        return 0.0
    return (mi - emi) / denominator
