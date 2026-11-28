"""Shared helpers of BE-16 (metric tables, module lookup, spans, comment masking, rules directory).

All helpers are pure and deterministic; nothing here starts processes or reads the wall clock."""

import math
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Literal

from app.domain.canonical import round_half_up
from app.domain.ids import file_id
from app.domain.models.common import CodeSpan, CoverageNote, LineSpan, SourceRef
from app.domain.models.facts import Fact
from app.domain.models.graph import ModulePartition
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.parse import LocTable
from app.pipeline.context import StepContext
from app.pipeline.step import PipelineStep

REPO = "repo:"
RULES_DIR = Path(__file__).resolve().parents[3] / "rules"
LINT_RULES = RULES_DIR / "lint"
CURATED_RULES = RULES_DIR / "curated"


def r6(value: float) -> float:
    return round_half_up(value, 6)


def source_of(step: PipelineStep, tool: str | None = None, tool_version: str | None = None) -> SourceRef:
    return SourceRef(
        step_id=step.id,
        step_version=step.version,
        module_id=step.module_id,
        tool=tool,
        tool_version=tool_version,
    )


def fact(
    step: PipelineStep,
    metric_id: str,
    entity_id: str,
    value: float | int | str | bool,
    label: str,
    *,
    unit: str | None = None,
    spans: tuple[CodeSpan, ...] = (),
    tool: str | None = None,
) -> Fact:
    return Fact.make(metric_id, entity_id, value, label, source_of(step, tool), unit=unit, spans=spans)


def metric_table(step_id: str, rows: Iterable[tuple[str, str, float | None]]) -> MetricTable:
    unique = {(m, e): v for m, e, v in rows}
    return MetricTable(
        step_id=step_id,
        rows=tuple(
            MetricRow(metric_id=m, entity_id=e, value=None if v is None else r6(v))
            for (m, e), v in sorted(unique.items())
        ),
    )


NoteStatus = Literal["reduced", "failed", "not_applicable", "skipped", "stubbed"]


def note(step: PipelineStep, status: NoteStatus, reason: str) -> CoverageNote:
    return CoverageNote(step_id=step.id, module_id=step.module_id, status=status, reason=reason)


def module_lookup(partition: ModulePartition | None) -> Callable[[str], str | None]:
    if partition is None:
        return lambda _path: None
    assignment = partition.assignment
    return lambda path: assignment.get(file_id(path))


def module_names(partition: ModulePartition | None) -> dict[str, str]:
    return {m.id: m.name for m in partition.modules} if partition is not None else {}


def code_lines(loc: LocTable | None) -> dict[str, int]:
    return {entry.path: entry.code for entry in loc.files} if loc is not None else {}


def lintable(inventory: FileInventory) -> tuple[InventoryFile, ...]:
    """Files a linter may report on: no generated, vendored, binary, asset or oversized files."""
    excluded = {FileClass.GENERATED, FileClass.VENDORED, FileClass.BINARY, FileClass.ASSET}
    return tuple(f for f in inventory.files if f.file_class not in excluded and not f.too_large)


def span(ctx: StepContext, path: str, start: int, end: int | None = None) -> CodeSpan:
    start = max(1, start)
    return ctx.span(path, LineSpan(start_line=start, end_line=max(start, end or start)))


def file_span(ctx: StepContext, path: str, lines: int | None) -> CodeSpan:
    return span(ctx, path, 1, max(1, lines or 1))


def pct(value: float) -> str:
    return f"{round_half_up(value * 100, 0):.0f} %"


def normalized_entropy(counts: Mapping[str, int] | Counter[str]) -> float | None:
    """Shannon entropy normalised to [0, 1] by ``log(k)`` (``shannon1948``); ``None`` without observations,
    ``0`` for a single category."""
    total = sum(counts.values())
    values = [c for c in counts.values() if c > 0]
    if total == 0:
        return None
    if len(values) < 2:
        return 0.0
    entropy = -sum((c / total) * math.log(c / total) for c in values)
    return r6(min(1.0, entropy / math.log(len(values))))


_C_LIKE = re.compile(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`", re.S)
_HASH = re.compile(r"#[^\n]*|\"\"\".*?\"\"\"|'''.*?'''|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.S)
HASH_COMMENT_LANGUAGES = frozenset({"python", "shell", "bash", "ruby", "yaml", "dockerfile", "toml"})


def mask_comments(text: str, language: str | None) -> str:
    """Replace comments by spaces (newlines kept, so line numbers stay valid). String literals are kept verbatim
    (they are matched only to skip comment markers inside them). Python triple-quoted strings count as comments
    (docstrings)."""
    pattern = _HASH if language in HASH_COMMENT_LANGUAGES else _C_LIKE

    def blank(match: re.Match[str]) -> str:
        token = match.group(0)
        is_comment = token.startswith(("//", "/*", "#", '"""', "'''"))
        return re.sub(r"[^\n]", " ", token) if is_comment else token

    return pattern.sub(blank, text)


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1
