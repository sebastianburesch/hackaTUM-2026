"""Shared class relationships and concern evidence for BE-12 steps."""

import re
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

import yaml

from app.domain.ids import symbol_id
from app.domain.models.common import LineSpan
from app.domain.models.graph import CodeGraph, EntityKind
from app.domain.models.syntax import Capability, FunctionDecl, SyntaxFile, SyntaxIndex, TypeDecl, TypeKind

CONCERNS_ROOT = Path(__file__).resolve().parents[3] / "rules/concerns"
IDENTIFIERS = re.compile(r"[A-Za-z_][\w$]*")


@dataclass(frozen=True)
class ClassSource:
    id: str
    syntax: SyntaxFile
    decl: TypeDecl
    methods: tuple[FunctionDecl, ...]


def class_sources(syntax: SyntaxIndex, graph: CodeGraph | None = None) -> tuple[ClassSource, ...]:
    identities = (
        {
            (entity.span.path, entity.qualified_name, entity.span.start_line): entity.id
            for entity in graph.entities
            if entity.kind in {EntityKind.CLASS, EntityKind.INTERFACE} and entity.span
        }
        if graph
        else {}
    )
    result = []
    known: set[str] = set()
    for file in syntax.files:
        if not file.has(Capability.TYPES):
            continue
        declarations: dict[str, list[FunctionDecl]] = defaultdict(list)
        for method in file.functions:
            if method.owner_type:
                declarations[method.owner_type].append(method)
        for decl in file.types:
            key = (file.path, decl.qualified_name, decl.span.start_line)
            ident = identities.get(key, symbol_id(file.language, decl.qualified_name))
            if ident in known:
                ident += f"@{file.path}:{decl.span.start_line}"
            known.add(ident)
            result.append(ClassSource(ident, file, decl, tuple(declarations[decl.qualified_name])))
    return tuple(sorted(result, key=lambda item: item.id))


def method_groups(item: ClassSource) -> tuple[tuple[tuple[str, ...], ...], float | None]:
    if not item.syntax.has(Capability.FIELD_ACCESS):
        return (), None
    methods = [method for method in item.methods if not method.is_constructor and not method.is_accessor]
    names = [method.signature for method in methods]
    fields_by_method = [set(method.field_accesses) for method in methods]
    by_field: dict[str, list[int]] = defaultdict(list)
    by_name: dict[str, list[int]] = defaultdict(list)
    parents = list(range(len(methods)))

    def root(n: int) -> int:
        while n != parents[n]:
            n = parents[n]
        return n

    def connect(a: int, b: int) -> None:
        a, b = root(a), root(b)
        parents[max(a, b)] = min(a, b)

    for i, method in enumerate(methods):
        by_name[method.name].append(i)
        for name in fields_by_method[i]:
            by_field[name].append(i)
    for related in by_field.values():
        for index in related[1:]:
            connect(related[0], index)
    for i, method in enumerate(methods):
        for call in method.intra_calls:
            for other in by_name.get(call.partition("(")[0], ()):
                connect(i, other)
    clusters: dict[int, list[str]] = defaultdict(list)
    for i, name in enumerate(names):
        clusters[root(i)].append(name)
    visible = [fields_by_method[i] for i, method in enumerate(methods) if method.is_public]
    n = len(visible)
    tight = sum(bool(a & b) for a, b in combinations(visible, 2)) / (n * (n - 1) / 2) if n > 1 else None
    return tuple(sorted(tuple(sorted(group)) for group in clusters.values())), tight


def concern_rules() -> dict[str, dict[str, set[str]]]:
    policy: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for path in sorted(CONCERNS_ROOT.glob("*.yaml")):
        document = yaml.safe_load(path.read_text()) or {}
        if not isinstance(document, dict):
            continue
        for name, spec in document.items():
            if isinstance(name, str) and isinstance(spec, dict):
                for field in ("imports", "names"):
                    values = spec.get(field)
                    if isinstance(values, list):
                        policy[name][field].update(item for item in values if isinstance(item, str))
    return policy


def concerns(source: ClassSource, rules: dict[str, dict[str, set[str]]]) -> dict[str, tuple[LineSpan, ...]]:
    decl, file = source.decl, source.syntax
    descriptors = [
        (part, decl.span)
        for part in (*decl.annotations, *decl.interfaces, *((decl.superclass,) if decl.superclass else ()))
    ]
    descriptors.extend(
        (field.type_name or "", field.span)
        for field in file.fields
        if field.owner_type == decl.qualified_name
    )
    for method in source.methods:
        descriptors.extend(
            (name, method.span)
            for name in (
                *method.annotations,
                *method.parameter_types,
                method.return_type or "",
                *method.foreign_calls,
            )
        )
    result = {}
    for tag, policy in sorted(rules.items()):
        named = [
            (part, span) for part, span in descriptors if set(IDENTIFIERS.findall(part)) & policy["names"]
        ]
        imports = [
            ref.span
            for ref in file.imports
            if ref.specifier in policy["imports"]
            or any(
                ref.specifier.startswith(prefix + sep)
                for prefix in policy["imports"]
                for sep in (".", "/", ":")
            )
        ]
        if not named and len(file.types) != 1:
            continue
        lines = {span for _, span in named} | set(imports)
        if lines:
            result[tag] = tuple(sorted(lines, key=lambda x: (x.start_line, x.end_line, x.start_col or 0)))
    return result


def domain_names(syntax: SyntaxIndex, layers: set[str]) -> tuple[set[str], set[str]]:
    all_short: dict[str, set[str]] = defaultdict(set)
    declared: set[str] = set()
    annotations = {"Entity", "Document", "Table", "Embeddable", "MappedSuperclass"}
    for file in syntax.files:
        for decl in file.types:
            all_short[decl.name].add(decl.qualified_name)
            parent = (decl.superclass or "").rsplit(".", 1)[-1]
            mapped = bool(annotations.intersection(decl.annotations)) or parent in {
                "Model",
                "DeclarativeBase",
            }
            if mapped or (file.path in layers and decl.kind not in {TypeKind.INTERFACE, TypeKind.ENUM}):
                declared.add(decl.qualified_name)
    short = {name for name, qualified in all_short.items() if len(qualified) == 1 and qualified <= declared}
    return declared, short
