"""Cognitive Complexity counting rules (Campbell 2018, SonarSource whitepaper) (Abschnitt 13.2).
Language plugins walk their own AST and drive :class:`CognitiveCounter`.

Rules implemented [VERIFIZIEREN against the whitepaper version used]:
- B1 increment (+1): if, else if, else, ternary, switch, for, foreach, while, do-while, catch, jumps to labels,
  each *sequence* of like binary logical operators, each recursive call
- B2 nesting level increases for: if, else if, else, ternary, switch, loops, catch, nested functions/lambdas
- B3 nesting increment (+nesting level): if, ternary, switch, loops, catch (NOT else if / else)
"""

from collections.abc import Sequence
from dataclasses import dataclass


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
