"""Shared helpers of BE-19 (file reading, facts, metric tables, YAML line handling).

Everything is read, never evaluated (Abschnitt 2.1): YAML goes through ``yaml.SafeLoader`` node composition (no
constructors, no tags), external ``$ref`` are only counted. All helpers are pure and deterministic.
"""

from collections.abc import Iterable, Iterator
from pathlib import PurePosixPath

import yaml

from app.domain.canonical import round_half_up
from app.domain.models.common import CodeSpan, CoverageNote, SourceRef
from app.domain.models.facts import Fact
from app.domain.models.inventory import FileClass, InventoryFile
from app.domain.models.metrics import MetricRow, MetricTable
from app.pipeline.context import MAX_SOURCE_BYTES, StepContext
from app.pipeline.step import PipelineStep

REPO = "repo:"
SKIPPED_CLASSES = frozenset({FileClass.VENDORED, FileClass.GENERATED, FileClass.BINARY})


def eligible(item: InventoryFile) -> bool:
    """Readable text file of the repository itself (no vendored/generated/binary, no symlinks, not too large)."""
    return (
        item.file_class not in SKIPPED_CLASSES
        and not item.too_large
        and item.size <= MAX_SOURCE_BYTES
        and not ({"gitlink", "symlink"} & set(item.reasons))
        and "\\" not in item.path
        and not any(part in {"", ".", "..", ".git"} for part in item.path.split("/"))
    )


def basename(path: str) -> str:
    return PurePosixPath(path).name


def read_text(ctx: StepContext, item: InventoryFile) -> str | None:
    """Content of an inventory file at the current snapshot (blob through the GitPort, else the checkout)."""
    try:
        data = (
            ctx.git.read_blob(item.blob, MAX_SOURCE_BYTES)
            if ctx.git is not None
            else ctx.read_source(item.path, MAX_SOURCE_BYTES)
        )
    except (OSError, ValueError, PermissionError):
        return None
    return data.decode("utf-8", errors="replace")


def compose_all(text: str) -> list[yaml.Node]:
    """YAML/JSON documents as node trees (safe, no object construction); ``[]`` on syntax errors."""
    try:
        return [node for node in yaml.compose_all(text, Loader=yaml.SafeLoader) if node is not None]
    except yaml.YAMLError:
        return []


def mapping_items(node: yaml.Node | None) -> Iterator[tuple[str, yaml.Node, yaml.Node]]:
    """``(key, key_node, value_node)`` of a mapping node with scalar keys."""
    if isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            if isinstance(key_node, yaml.ScalarNode):
                yield str(key_node.value), key_node, value_node


def child(node: yaml.Node | None, key: str) -> yaml.Node | None:
    return next((value for k, _kn, value in mapping_items(node) if k == key), None)


def scalar(node: yaml.Node | None) -> str | None:
    return str(node.value) if isinstance(node, yaml.ScalarNode) and node.value != "" else None


def first_line(node: yaml.Node) -> int:
    return int(node.start_mark.line) + 1


def last_line(node: yaml.Node) -> int:
    """1-based last line of a node (PyYAML's end mark points behind the node)."""
    end = node.end_mark
    line = int(end.line) + (1 if end.column > 0 else 0)
    return max(first_line(node), line)


def walk_scalars(node: yaml.Node) -> Iterator[tuple[str | None, yaml.ScalarNode]]:
    """All scalar values with their mapping key; each node is visited once (alias-safe, no expansion bombs)."""
    seen: set[int] = set()
    stack: list[tuple[str | None, yaml.Node]] = [(None, node)]
    while stack:
        key, current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, yaml.ScalarNode):
            yield key, current
        elif isinstance(current, yaml.MappingNode):
            for k, _kn, value in reversed(list(mapping_items(current))):
                stack.append((k, value))
        elif isinstance(current, yaml.SequenceNode):
            stack.extend((key, item) for item in reversed(current.value))


def source_of(step: PipelineStep) -> SourceRef:
    return SourceRef(step_id=step.id, step_version=step.version, module_id=step.module_id)


def fact(
    step: PipelineStep,
    metric_id: str,
    entity_id: str,
    value: float | int,
    label: str,
    spans: Iterable[CodeSpan] = (),
) -> Fact:
    ordered = tuple(sorted(spans, key=lambda s: s.sort_key))[:20]
    return Fact.make(metric_id, entity_id, value, label, source_of(step), spans=ordered)


def r6(value: float) -> float:
    return round_half_up(value, 6)


def metric_table(step_id: str, rows: Iterable[tuple[str, str, float | None]]) -> MetricTable:
    unique = {(m, e): v for m, e, v in rows}
    return MetricTable(
        step_id=step_id,
        rows=tuple(
            MetricRow(metric_id=m, entity_id=e, value=None if v is None else r6(v))
            for (m, e), v in sorted(unique.items())
        ),
    )


def reduced(step: PipelineStep, reason: str) -> CoverageNote:
    return CoverageNote(step_id=step.id, module_id=step.module_id, status="reduced", reason=reason)


def sorted_spans(spans: Iterable[CodeSpan]) -> tuple[CodeSpan, ...]:
    unique = {(s.repo, s.path, s.start_line, s.end_line, s.commit_sha): s for s in spans}
    return tuple(unique[k] for k in sorted(unique))
