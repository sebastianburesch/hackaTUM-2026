"""Ranking helpers (Abschnitt 15, BE-23/BE-24): deterministic top-N, diversity rule, bundling of findings at
the same node. Inputs are always explicit priorities; the LLM never influences them (Abschnitt 2.4)."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class RankItem:
    key: str
    """Fingerprint."""
    priority: float
    rule_id: str
    module: str
    """Module/node the item belongs to (diversity), e.g. ``module:exercise``."""
    node: str
    """Primary entity for bundling."""


def ranked(items: Sequence[RankItem]) -> list[RankItem]:
    """Sort by (−priority, key): ties are broken by the fingerprint."""
    return sorted(items, key=lambda item: (-item.priority, item.key))


def top_n(items: Sequence[RankItem], n: int) -> list[RankItem]:
    return ranked(items)[: max(0, n)]


def diversify(items: Sequence[RankItem], n: int, max_per_rule: int, max_per_module: int) -> list[RankItem]:
    """Greedy pass over the ranked items skipping those that exceed the per-rule/per-module caps. If fewer than
    ``n`` items satisfy the caps, the remaining slots are filled with the best skipped items (the list is never
    shorter than ``min(n, len(items))``)."""
    chosen: list[RankItem] = []
    skipped: list[RankItem] = []
    per_rule: dict[str, int] = defaultdict(int)
    per_module: dict[str, int] = defaultdict(int)
    for item in ranked(items):
        if len(chosen) >= n:
            break
        if per_rule[item.rule_id] >= max_per_rule or per_module[item.module] >= max_per_module:
            skipped.append(item)
            continue
        chosen.append(item)
        per_rule[item.rule_id] += 1
        per_module[item.module] += 1
    for item in skipped:
        if len(chosen) >= n:
            break
        chosen.append(item)
    return ranked(chosen)


@dataclass(frozen=True)
class Bundle:
    primary: str
    bundled: tuple[str, ...]
    node: str
    priority: float


def bundle_by_node(items: Sequence[RankItem], bonus_per_signal: float = 0.1) -> list[Bundle]:
    """Bundle findings at the same node into one Fix-First entry [POC]: priority = max + bonus · max per further
    signal; the primary is the highest-priority item. Returned ranked (−priority, primary)."""
    groups: dict[str, list[RankItem]] = defaultdict(list)
    for item in items:
        groups[item.node].append(item)
    bundles = []
    for node, members in groups.items():
        ordered = ranked(members)
        top = ordered[0]
        priority = top.priority * (1 + bonus_per_signal * (len(ordered) - 1))
        bundles.append(
            Bundle(primary=top.key, bundled=tuple(m.key for m in ordered[1:]), node=node, priority=priority)
        )
    return sorted(bundles, key=lambda b: (-b.priority, b.primary))
