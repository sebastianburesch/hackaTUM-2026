"""Derived coding conventions (BE-16): identifier naming styles per (language, identifier kind) and the
"Konventions-Entropie" – normalised Shannon entropy of the style distribution (``shannon1948``).

Single-word lower-case identifiers (``name``) fit camelCase *and* snake_case and are therefore not counted;
single-word capitalised identifiers (``Order``) count as PascalCase only for classes, otherwise they are ignored too.
"""

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from app.domain.models.syntax import IdentKind, SyntaxFile
from app.steps.quality._common import r6

STYLES = ("camelCase", "PascalCase", "snake_case", "SCREAMING_SNAKE_CASE")
_CAMEL = re.compile(r"^_*[a-z][a-z0-9]*(?:[A-Z][a-z0-9]*)+$")
_PASCAL = re.compile(r"^_*[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)*$")
_SNAKE = re.compile(r"^_*[a-z][a-z0-9]*(?:_[a-z0-9]+)+_*$")
_SCREAMING = re.compile(r"^_*[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+_*$|^[A-Z]{2,}[0-9]*$")
_SINGLE_UPPER = re.compile(r"^_*[A-Z][a-z0-9]+$")


def naming_style(identifier: str, kind: IdentKind) -> str | None:
    """Style of one identifier, ``None`` = ambiguous or unclassifiable."""
    if _SNAKE.match(identifier):
        return "snake_case"
    if _SCREAMING.match(identifier):
        return "SCREAMING_SNAKE_CASE"
    if _CAMEL.match(identifier):
        return "camelCase"
    if _SINGLE_UPPER.match(identifier):
        return "PascalCase" if kind is IdentKind.CLASS else None
    if _PASCAL.match(identifier):
        return "PascalCase"
    return None


@dataclass(frozen=True)
class KindConvention:
    language: str
    kind: IdentKind
    counts: dict[str, int]
    dominant: str
    conformance: float
    entropy: float
    """Normalised over the four styles: ``H / log(4)``."""
    minority_files: tuple[tuple[str, int], ...]
    """Files with the most identifiers outside the dominant style: (path, count), most first."""

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def kind_conventions(files: tuple[SyntaxFile, ...] | list[SyntaxFile]) -> list[KindConvention]:
    counts: dict[tuple[str, IdentKind], Counter[str]] = defaultdict(Counter)
    per_file: dict[tuple[str, IdentKind], dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    for syntax in files:
        if syntax.is_generated:
            continue
        for kind, identifiers in syntax.identifiers.items():
            if kind is IdentKind.FILE:
                continue
            for identifier in identifiers:
                style = naming_style(identifier, kind)
                if style is not None:
                    counts[(syntax.language, kind)][style] += 1
                    per_file[(syntax.language, kind)][syntax.path][style] += 1
    result = []
    for (language, kind), counter in sorted(counts.items(), key=lambda kv: (kv[0][0], kv[0][1].value)):
        total = sum(counter.values())
        dominant = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        entropy = -sum((c / total) * math.log(c / total) for c in counter.values() if c)
        minority = sorted(
            (
                (path, sum(v for s, v in styles.items() if s != dominant))
                for path, styles in per_file[(language, kind)].items()
            ),
            key=lambda item: (-item[1], item[0]),
        )
        result.append(
            KindConvention(
                language=language,
                kind=kind,
                counts=dict(sorted(counter.items())),
                dominant=dominant,
                conformance=r6(counter[dominant] / total),
                entropy=r6(min(1.0, entropy / math.log(len(STYLES)))),
                minority_files=tuple((p, n) for p, n in minority if n > 0),
            )
        )
    return result


def convention_entropy(conventions: list[KindConvention]) -> float | None:
    """Identifier-weighted mean of the per-(language, kind) entropies; ``None`` without identifiers."""
    total = sum(c.total for c in conventions)
    if total == 0:
        return None
    return r6(sum(c.entropy * c.total for c in conventions) / total)
