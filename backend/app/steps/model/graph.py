"""Build typed graphs and aggregate source-level dependency evidence."""

import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass, field

from app.domain.ids import dir_id, file_id, repo_id, subsystem_id, symbol_id
from app.domain.models.common import CodeSpan, LineSpan
from app.domain.models.graph import MAX_EDGE_EVIDENCE, CodeGraph, Edge, EdgeKind, Entity, EntityKind
from app.domain.models.inventory import FileClass, FileInventory, SourceRole
from app.domain.models.parse import DependencyEdges, LocTable
from app.domain.models.syntax import SyntaxIndex, TypeKind
from app.pipeline.context import StepContext
from app.steps.model.partition import StructuralPartition

TRIM_TYPE = re.compile(r"\b(?:[\w$]+\.)*[\w$]+")
IMPORTS = frozenset({EdgeKind.IMPORTS, EdgeKind.REFERENCES})


@dataclass
class Evidence:
    weight: float = 0.0
    product_weight: float = 0.0
    sites: list[tuple[bool, bool, CodeSpan]] = field(default_factory=list)


class Builder:
    def __init__(self) -> None:
        self.entities: dict[str, Entity] = {}
        self.edges: dict[tuple[EdgeKind, str, str], Evidence] = defaultdict(Evidence)

    def entity(self, node: Entity) -> None:
        self.entities[node.id] = node
        if node.parent_id is not None:
            self.edge(EdgeKind.CONTAINS, node.parent_id, node.id, 1.0)

    def edge(
        self,
        kind: EdgeKind,
        source: str,
        target: str,
        weight: float,
        span: CodeSpan | None = None,
        *,
        product: bool = False,
        clean: bool = True,
    ) -> None:
        if source == target:
            return
        edge = self.edges[(kind, source, target)]
        edge.weight += weight
        edge.product_weight += weight if product else 0.0
        if span is not None:
            edge.sites.append((not product, not clean, span))

    def build(self) -> CodeGraph:
        edges = []
        for (kind, source, target), contribution in self.edges.items():
            candidates = sorted(
                contribution.sites,
                key=lambda entry: (
                    entry[0],
                    entry[1],
                    entry[2].path,
                    entry[2].start_line,
                    entry[2].end_line,
                ),
            )
            unique = dict.fromkeys(span for _, _, span in candidates)
            edges.append(
                Edge.make(
                    kind,
                    source,
                    target,
                    contribution.weight,
                    tuple(unique)[:MAX_EDGE_EVIDENCE],
                    contribution.product_weight,
                )
            )
        return CodeGraph(
            entities=tuple(sorted(self.entities.values(), key=lambda entity: entity.id)),
            edges=tuple(sorted(edges, key=lambda edge: edge.id)),
        )


def build_graph(
    ctx: StepContext,
    inventory: FileInventory,
    syntax: SyntaxIndex,
    dependencies: DependencyEdges,
    loc: LocTable | None,
    partition: StructuralPartition,
) -> CodeGraph:
    builder = Builder()
    loc_by_path = {row.path: row for row in loc.files} if loc is not None else {}
    files = {item.path: item for item in inventory.analyzed()}
    parsed = syntax.by_path()
    repository = repo_id()
    root_attributes: dict[str, str | int | float | bool] = {"partition_reason": partition.reason}
    if partition.depth is not None:
        root_attributes["partition_depth"] = partition.depth
    builder.entity(
        Entity(
            id=repository,
            kind=EntityKind.REPO,
            name=ctx.analysis.repo_key or "Repository",
            attributes=root_attributes,
        )
    )

    scopes = {module.subsystem for module in partition.modules if module.subsystem}
    use_subsystems = len(scopes) > 1
    for module in partition.modules:
        parent = repository
        if module.subsystem and use_subsystems:
            parent = subsystem_id(module.subsystem)
            if parent not in builder.entities:
                builder.entity(
                    Entity(
                        id=parent,
                        kind=EntityKind.SUBSYSTEM,
                        name=module.subsystem,
                        parent_id=repository,
                        qualified_name=module.subsystem,
                    )
                )
        attributes: dict[str, str | int | float | bool] = {
            "code_lines": module.code_lines,
            "files": module.file_count,
        }
        if module.feature_group:
            attributes["feature_group"] = module.feature_group
        if module.subsystem:
            attributes["subsystem"] = module.subsystem
        builder.entity(
            Entity(
                id=module.id,
                kind=EntityKind.MODULE,
                name=module.name,
                parent_id=parent,
                language=module.language,
                attributes=attributes,
            )
        )

    dirs: dict[str, str] = {}
    directory_modules: dict[str, set[str]] = defaultdict(set)
    for path in files:
        directory_modules[posixpath.dirname(path)].add(partition.assignment[file_id(path)])
    for path, item in sorted(files.items()):
        fid = file_id(path)
        module_id = partition.assignment[fid]
        directory = posixpath.dirname(path)
        parent = module_id
        if directory:
            parent = dir_id(directory)
            if len(directory_modules[directory]) > 1:
                parent += "@" + module_id
            if parent not in builder.entities:
                builder.entity(
                    Entity(
                        id=parent,
                        kind=EntityKind.DIR,
                        name=posixpath.basename(directory),
                        qualified_name=directory,
                        parent_id=module_id,
                    )
                )
            dirs[path] = parent
        parsed_file = parsed.get(path)
        language = parsed_file.language if parsed_file else item.language
        local_loc = loc_by_path.get(path)
        lines = sum((local_loc.code, local_loc.comment, local_loc.blank)) if local_loc else 1
        plugin = ctx.languages.best_for(path) if parsed_file else None
        layer = plugin.layer_hint(path, parsed_file) if plugin and parsed_file else None
        builder.entity(
            Entity(
                id=fid,
                kind=EntityKind.FILE,
                name=posixpath.basename(path),
                parent_id=parent,
                language=language,
                span=ctx.span(path, LineSpan(start_line=1, end_line=max(1, lines))),
                layer=layer,
                attributes={
                    "code_lines": local_loc.code if local_loc else 0,
                    "test": item.file_class == FileClass.TEST,
                    "role": item.role.value if item.role else "",
                    "syntax_errors": bool(parsed_file and parsed_file.has_syntax_errors),
                },
            )
        )

    by_directory: dict[str, list[str]] = defaultdict(list)
    for path in files:
        by_directory[posixpath.dirname(path)].append(path)
    for dep in dependencies.imports:
        if dep.source not in files or dep.target is None:
            continue
        source = builder.entities[file_id(dep.source)]
        targets = [dep.target] if dep.target_kind == "file" else by_directory.get(dep.target, [])
        targets = [
            path
            for path in targets
            if path in files
            and path != dep.source
            and (
                source.language == builder.entities[file_id(path)].language
                or {source.language, builder.entities[file_id(path)].language} == {"java", "kotlin"}
            )
        ]
        for path in sorted(targets):
            target = builder.entities[file_id(path)]
            kind = EdgeKind.REFERENCES if dep.kind in {"reference", "same_package"} else EdgeKind.IMPORTS
            product = not dep.type_only and all(
                item.file_class == FileClass.SOURCE and item.role is SourceRole.PRODUCTION
                for item in (files[dep.source], files[path])
            )
            clean = not (source.attributes["syntax_errors"] or target.attributes["syntax_errors"])
            pairs = [
                (source.id, target.id),
                (partition.assignment[source.id], partition.assignment[target.id]),
            ]
            if dep.source in dirs and path in dirs:
                pairs.append((dirs[dep.source], dirs[path]))
            for a, b in pairs:
                builder.edge(kind, a, b, dep.weight / len(targets), dep.span, product=product, clean=clean)

    add_symbols(ctx, builder, syntax)
    return builder.build()


def add_symbols(ctx: StepContext, builder: Builder, syntax: SyntaxIndex) -> None:
    names: dict[tuple[str, str], list[str]] = defaultdict(list)
    scoped: dict[tuple[str, str], str] = {}
    by_type: list[tuple[str, str, str, tuple[str, ...], CodeSpan]] = []
    by_method: dict[tuple[str, str], list[str]] = defaultdict(list)
    calls: list[tuple[str, str, str, tuple[str, ...], tuple[str, ...], CodeSpan]] = []

    for file in syntax.files:
        fid = file_id(file.path)
        if fid not in builder.entities:
            continue
        lang = file.language
        for decl in file.types:
            ident = symbol_id(lang, decl.qualified_name)
            if ident in builder.entities:
                ident += f"@{file.path}:{decl.span.start_line}"
            scoped[file.path, decl.qualified_name] = ident
            for name in {decl.name, decl.qualified_name}:
                names[lang, name].append(ident)
            span = ctx.span(file.path, decl.span)
            parents = decl.interfaces + ((decl.superclass,) if decl.superclass else ())
            by_type.append((file.path, lang, ident, parents, span))
            enclosing = decl.qualified_name.rpartition(".")[0]
            parent = scoped.get((file.path, enclosing), fid)
            builder.entity(
                Entity(
                    id=ident,
                    kind=EntityKind.INTERFACE if decl.kind is TypeKind.INTERFACE else EntityKind.CLASS,
                    name=decl.name,
                    qualified_name=decl.qualified_name,
                    parent_id=parent,
                    language=lang,
                    span=span,
                    attributes={"abstract": decl.is_abstract, "type_kind": decl.kind.value},
                )
            )
        for function in file.functions:
            parent = scoped.get((file.path, function.owner_type or ""), fid)
            qualified = f"{function.owner_type or file.path}.{function.signature}"
            ident = symbol_id(lang, qualified)
            if ident in builder.entities:
                ident += f"@{file.path}:{function.span.start_line}:{function.span.start_col or 0}"
            span = ctx.span(file.path, function.span)
            builder.entity(
                Entity(
                    id=ident,
                    kind=EntityKind.METHOD if function.owner_type else EntityKind.FUNCTION,
                    name=function.name,
                    qualified_name=qualified,
                    parent_id=parent,
                    language=lang,
                    span=span,
                )
            )
            by_method[parent, function.name].append(ident)
            used = function.parameter_types + ((function.return_type,) if function.return_type else ())
            calls.append((lang, ident, parent, function.intra_calls, used, span))

    def resolve(lang: str, name: str, path: str) -> str | None:
        local = scoped.get((path, name))
        if local is not None:
            return local
        choices = names.get((lang, name), [])
        return choices[0] if len(choices) == 1 else None

    for path, lang, ident, parents, span in by_type:
        for name in parents:
            bare = name.split("<", 1)[0]
            target = resolve(lang, bare, path)
            if target is not None:
                builder.edge(EdgeKind.INHERITS, ident, target, 1.0, span)
    for lang, ident, parent, callee_names, uses, span in calls:
        for name in callee_names:
            method_targets = by_method.get((parent, name.split("(", 1)[0]), [])
            if len(method_targets) == 1:
                builder.edge(EdgeKind.CALLS, ident, method_targets[0], 1.0, span)
        for name in sorted({word for use in uses for word in TRIM_TYPE.findall(use)}):
            target = resolve(lang, name, span.path)
            if target is not None:
                builder.edge(EdgeKind.USES_TYPE, ident, target, 1.0, span)
