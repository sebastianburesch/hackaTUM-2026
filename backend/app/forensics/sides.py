"""Files involved in an erosion and the sides they belong to (from ``model.graph`` and ``model.modules`` at HEAD).

- module cycle: one side per module, only files that carry an edge between modules of the cycle
- file cycle: every file its own side
- layer violation / API bypass: sources · targets of the violating edges

Findings without stored edge IDs (layer violations, API bypasses) use the file edges of the graph between their
files or modules instead.
"""

from collections import defaultdict
from collections.abc import Callable

from app.domain.ids import path_of
from app.domain.models.findings import Finding
from app.domain.models.forensics import ErosionKind
from app.domain.models.graph import CodeGraph, Edge, EdgeKind, ModulePartition

_FILE_EDGES = (EdgeKind.IMPORTS, EdgeKind.REFERENCES, EdgeKind.CALLS, EdgeKind.USES_TYPE, EdgeKind.INHERITS)


def sides(
    finding: Finding, kind: ErosionKind, graph: CodeGraph | None, partition: ModulePartition | None
) -> tuple[tuple[str, ...], ...]:
    assignment = partition.assignment if partition else {}

    def module(file_path: str) -> str | None:
        return assignment.get(f"file:{file_path}")

    file_edges = [
        e
        for e in (graph.edges if graph else ())
        if e.kind in _FILE_EDGES and e.source.startswith("file:") and e.target.startswith("file:")
    ]
    by_id = {e.id: e for e in graph.edges} if graph else {}
    edges: list[Edge] = [by_id[i] for i in finding.edge_ids if i in by_id]
    if not edges:
        edges = _derived_edges(finding, kind, file_edges, module)

    groups: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        if edge.source.startswith("module:"):
            sources = {span.path for span in edge.evidence}
            targets = {
                p
                for e in file_edges
                if path_of(e.source) in sources and (p := path_of(e.target)) and module(p) == edge.target
            }
            src_key, tgt_key = edge.source, edge.target
        else:
            source, target = path_of(edge.source), path_of(edge.target)
            sources = {source} if source else set()
            targets = {target} if target else set()
            src_key = module(source or "") or edge.source
            tgt_key = module(target or "") or edge.target
        for path in sources:
            groups[_key(kind, path, src_key, "source")].add(path)
        for path in targets:
            groups[_key(kind, path, tgt_key, "target")].add(path)
    if kind in ("layer_violation", "api_bypass") and "source" in groups and "target" in groups:
        groups["target"] -= groups["source"]
    return tuple(tuple(sorted(groups[k])) for k in sorted(groups) if groups[k])


def _key(kind: ErosionKind, path: str, module_key: str, role: str) -> str:
    if kind == "module_cycle":
        return module_key
    if kind == "file_cycle":
        return path
    return role


def _derived_edges(
    finding: Finding, kind: ErosionKind, file_edges: list[Edge], module: Callable[[str], str | None]
) -> list[Edge]:
    files = {p for e in finding.entity_ids if (p := path_of(e)) and e.startswith("file:")}
    files |= {s.path for s in finding.all_spans}
    modules = {e for e in finding.entity_ids if e.startswith("module:")}
    result = []
    for edge in file_edges:
        source, target = path_of(edge.source) or "", path_of(edge.target) or ""
        if kind in ("layer_violation", "file_cycle"):
            if source in files and target in files:
                result.append(edge)
        else:
            src_mod, tgt_mod = module(source), module(target)
            if src_mod != tgt_mod and src_mod in modules and tgt_mod in modules:
                result.append(edge)
    return result
