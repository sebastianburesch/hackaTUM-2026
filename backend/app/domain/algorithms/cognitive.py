"""Cognitive Complexity counting rules (Campbell 2018, SonarSource whitepaper) over a language-neutral node
categorization (Abschnitt 13.2). Language plugins map their AST node types to :class:`Category` and call
:func:`cognitive_complexity` (or drive :class:`CognitiveCounter` directly).

Rules implemented [VERIFIZIEREN against the whitepaper version used]:
- B1 increment (+1): if, else if, else, ternary, switch, for, foreach, while, do-while, catch, jumps to labels,
  each *sequence* of like binary logical operators, each recursive call
- B2 nesting level increases for: if, else if, else, ternary, switch, loops, catch, nested functions/lambdas
- B3 nesting increment (+nesting level): if, ternary, switch, loops, catch (NOT else if / else)
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Generic, TypeVar

N = TypeVar("N")


class Category(StrEnum):
    STRUCTURAL = "structural"
    """if, ternary, switch, for, foreach, while, do-while, catch: +1 +nesting, increases nesting."""
    HYBRID = "hybrid"
    """else if, else: +1 without nesting increment, increases nesting for its body."""
    NESTING = "nesting"
    """nested function, lambda, closure: increases nesting only."""
    JUMP = "jump"
    """goto LABEL, break LABEL, continue LABEL: +1."""
    LOGICAL_SEQUENCE = "logical_sequence"
    """A binary logical expression; ``operators`` yields its flattened operator sequence."""
    RECURSION = "recursion"
    """A recursive call: +1."""


@dataclass
class CognitiveCounter:
    total: int = 0
    nesting: int = 0
    max_nesting: int = 0

    def enter(self) -> None:
        self.nesting += 1
        self.max_nesting = max(self.max_nesting, self.nesting)

    def leave(self) -> None:
        if self.nesting == 0:
            raise ValueError("unbalanced nesting")
        self.nesting -= 1

    def structural(self) -> None:
        self.total += 1 + self.nesting

    def hybrid(self) -> None:
        self.total += 1

    def jump(self) -> None:
        self.total += 1

    def recursion(self) -> None:
        self.total += 1

    def logical_sequence(self, operators: Sequence[str]) -> None:
        """+1 for each run of like operators: ``a && b && c`` → 1, ``a && b || c`` → 2."""
        previous: str | None = None
        for operator in operators:
            if operator != previous:
                self.total += 1
            previous = operator


@dataclass(frozen=True)
class NodeAdapter(Generic[N]):
    """How to read a plugin's tree. ``category`` returns ``None`` for neutral nodes."""

    category: Callable[[N], Category | None]
    children: Callable[[N], Iterable[N]]
    operators: Callable[[N], Sequence[str]]
    """For ``LOGICAL_SEQUENCE`` nodes: the operators of the *flattened* expression (nested logical
    sub-expressions of the same tree are then not visited as separate sequences)."""
    nesting_children: Callable[[N], Iterable[N]] | None = None
    """Children that are inside the nested body (default: all children). Conditions of an ``if`` are usually
    NOT nested; plugins that care return only the body here and the rest via ``children``."""


def cognitive_complexity(root: N, adapter: NodeAdapter[N]) -> tuple[int, int]:
    """(cognitive complexity, maximum nesting depth) of the function rooted at ``root`` (the function node
    itself is not counted as nesting)."""
    counter = CognitiveCounter()

    def walk(node: N, logical_parent: bool) -> None:
        category = adapter.category(node)
        if category is Category.LOGICAL_SEQUENCE:
            if not logical_parent:
                counter.logical_sequence(adapter.operators(node))
            for child in adapter.children(node):
                walk(child, True)
            return
        if category in (Category.STRUCTURAL, Category.HYBRID, Category.NESTING):
            if category is Category.STRUCTURAL:
                counter.structural()
            elif category is Category.HYBRID:
                counter.hybrid()
            nested = (
                list(adapter.nesting_children(node))
                if adapter.nesting_children
                else list(adapter.children(node))
            )
            nested_ids = {id(c) for c in nested}
            for child in adapter.children(node):
                if id(child) not in nested_ids:
                    walk(child, False)
            counter.enter()
            for child in nested:
                walk(child, False)
            counter.leave()
            return
        if category is Category.JUMP:
            counter.jump()
        elif category is Category.RECURSION:
            counter.recursion()
        for child in adapter.children(node):
            walk(child, False)

    for child in adapter.children(root):
        walk(child, False)
    return counter.total, counter.max_nesting
