"""Pure TypeScript, JavaScript, Vue and Svelte script extraction."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from importlib import import_module
from typing import TYPE_CHECKING, cast

from app.domain.algorithms.cognitive import CognitiveCounter
from app.domain.models.common import LineSpan, Tier
from app.domain.models.contracts import Endpoint, HttpCall, HttpMethod, MessageRef, normalize_route
from app.domain.models.syntax import (
    Capability,
    FieldDecl,
    FunctionDecl,
    IdentKind,
    ImportRef,
    SignatureRef,
    SyntaxFile,
    TypeDecl,
    TypeKind,
)

if TYPE_CHECKING:
    from tree_sitter import Node  # type: ignore[import-not-found, unused-ignore]

TS_EXT = frozenset({".ts", ".tsx", ".mts", ".cts"})
SCRIPT = re.compile(rb"<script\b[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
TYPE_IMPORT = re.compile(r"^(?:import|export)\s+type\s+")
NAMED_IMPORTS = re.compile(r"^import\s*\{([^}]+)\}\s*from\b", re.DOTALL)
TYPE_CONTEXT = frozenset(
    {
        "type_annotation",
        "type_alias_declaration",
        "interface_declaration",
        "type_arguments",
        "implements_clause",
        "type_query",
        "conditional_type",
        "intersection_type",
    }
)
FUNCTIONS = frozenset(
    {
        "function_declaration",
        "generator_function_declaration",
        "function_expression",
        "arrow_function",
        "method_definition",
        "method_signature",
    }
)
STRUCTURES = frozenset(
    {
        "if_statement",
        "switch_statement",
        "ternary_expression",
        "for_statement",
        "for_in_statement",
        "while_statement",
        "do_statement",
        "catch_clause",
    }
)
VERBS: tuple[HttpMethod, ...] = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")
ROUTERS = frozenset({"app", "router", "server", "fastify", "koa", "express"})
HTTP_OBJECTS = frozenset({"http", "httpclient", "axios", "api", "client", "apiclient", "ky"})


def txt(node: Node | None) -> str:
    return node.text.decode("utf-8", errors="replace") if node is not None and node.text is not None else ""


def value(node: Node, name: str) -> str:
    return txt(node.child_by_field_name(name))


def span(node: Node) -> LineSpan:
    return LineSpan(
        start_line=node.start_point.row + 1,
        end_line=node.end_point.row + 1,
        start_col=node.start_point.column,
        end_col=node.end_point.column,
    )


def walk(root: Node) -> Iterator[Node]:
    pending = [root]
    while pending:
        node = pending.pop()
        yield node
        pending.extend(reversed(node.named_children))


def ancestors(node: Node) -> Iterator[Node]:
    current = node.parent
    while current is not None:
        yield current
        current = current.parent


def script_source(source: bytes) -> bytes:
    masked = bytearray(byte if byte in (10, 13) else 32 for byte in source)
    for script in SCRIPT.finditer(source):
        a, b = script.span(1)
        masked[a:b] = source[a:b]
    return bytes(masked)


def literal(node: Node | None, *, interpolation: bool = False) -> str | None:
    raw = txt(node)
    if node is None or len(raw) < 2:
        return None
    if node.type == "string":
        return raw[1:-1]
    if node.type == "template_string" and (
        interpolation or not any(c.type == "template_substitution" for c in node.named_children)
    ):
        return raw[1:-1]
    return None


def named_type_import(raw: str) -> bool:
    match = NAMED_IMPORTS.match(raw)
    if not match:
        return False
    names = [item.strip() for item in match[1].split(",") if item.strip()]
    return bool(names) and all(re.match(r"type\s+[\w$]+", item) for item in names)


def first_argument(node: Node) -> Node | None:
    args = node.child_by_field_name("arguments")
    return args.named_children[0] if args is not None and args.named_children else None


def extract_import(node: Node, declarations: bool) -> tuple[ImportRef | None, bool]:
    raw = txt(node)
    if node.type in {"import_statement", "export_statement"}:
        module = literal(node.child_by_field_name("source"))
        if module:
            return ImportRef(
                raw=" ".join(raw.split()),
                specifier=module,
                span=span(node),
                kind="standard" if node.type == "import_statement" else "reexport",
                type_only=declarations or bool(TYPE_IMPORT.match(raw)) or named_type_import(raw),
            ), False
    if node.type == "call_expression":
        importer = value(node, "function")
        if importer in {"require", "import"}:
            module = literal(first_argument(node))
            if not module:
                return None, True
            type_only = declarations or any(parent.type in TYPE_CONTEXT for parent in ancestors(node))
            return ImportRef(
                raw=" ".join(raw.split()),
                specifier=module,
                span=span(node),
                kind="require" if importer == "require" else "dynamic",
                type_only=type_only,
            ), False
    return None, False


def decl_name(node: Node) -> str:
    name = value(node, "name")
    parent = node.parent
    if not name and parent is not None and parent.type in {"variable_declarator", "public_field_definition"}:
        return value(parent, "name")
    return name


def annotations_for(node: Node) -> dict[str, str | None]:
    decorators = [c for c in node.named_children if c.type == "decorator"]
    sibling = node.prev_named_sibling
    while sibling is not None and sibling.type == "decorator":
        decorators.insert(0, sibling)
        sibling = sibling.prev_named_sibling
    result: dict[str, str | None] = {}
    for decorator in decorators:
        if not decorator.named_children:
            continue
        content = decorator.named_children[0]
        name = value(content, "function") if content.type == "call_expression" else txt(content)
        if name:
            result[name.rsplit(".", 1)[-1]] = literal(first_argument(content))
    return result


def conditional_score(body: Node, name: str) -> tuple[int, int]:
    score = CognitiveCounter()

    def visit(node: Node, elif_branch: bool = False) -> None:
        operator = value(node, "operator")
        parent = node.parent
        if (
            node.type == "binary_expression"
            and operator in {"&&", "||"}
            and (
                parent is None or parent.type != "binary_expression" or value(parent, "operator") != operator
            )
        ):
            score.logical_sequence((operator,))
        if node.type == "call_expression" and value(node, "function") in {name, "this." + name}:
            score.recursion()
        if node.type in {"break_statement", "continue_statement"} and node.named_children:
            score.jump()
        if node.type in STRUCTURES:
            if elif_branch:
                score.hybrid()
            else:
                score.structural()
        nested = node.type in STRUCTURES or node.type in FUNCTIONS
        if nested:
            score.enter()
        alternative = node.child_by_field_name("alternative")
        for child in node.named_children:
            if child != alternative:
                visit(child)
        if nested:
            score.leave()
        if alternative is not None and alternative.named_children:
            part = alternative.named_children[-1]
            if part.type == "if_statement":
                visit(part, True)
            else:
                score.hybrid()
                score.enter()
                visit(part)
                score.leave()

    visit(body)
    return score.total, score.max_nesting


def type_name(node: Node, field: str) -> str | None:
    return value(node, field).lstrip(": ").strip() or None


def function(node: Node, name: str, owner: str | None, member_names: set[str]) -> FunctionDecl:
    params = node.child_by_field_name("parameters")
    parameters = (
        tuple(
            type_name(param, "type") or "unknown"
            for param in params.named_children
            if param.type != "comment"
        )
        if params
        else ()
    )
    returns = type_name(node, "return_type")
    body = node.child_by_field_name("body")
    accessed: set[str] = set()
    intra: set[str] = set()
    foreign: set[str] = set()
    score = nesting = None
    if body is not None:
        score, nesting = conditional_score(body, name)
        for part in walk(body):
            if part.type == "member_expression" and value(part, "object") == "this":
                prop = value(part, "property")
                if prop in member_names and (part.parent is None or part.parent.type != "call_expression"):
                    accessed.add(prop)
            if part.type == "call_expression":
                callee = value(part, "function")
                if callee.startswith("this.") and callee.count(".") == 1:
                    intra.add(callee.rsplit(".", 1)[-1])
                elif "." in callee:
                    foreign.add(callee)
    modifiers = {txt(x) for x in node.children if x.type in {"static", "accessibility_modifier"}}
    return FunctionDecl(
        name=name,
        owner_type=owner,
        signature=f"{name}({', '.join(parameters)})",
        parameter_types=parameters,
        return_type=returns,
        span=span(node),
        field_accesses=tuple(sorted(accessed)),
        intra_calls=tuple(sorted(intra)),
        foreign_calls=tuple(sorted(foreign)),
        cognitive=score,
        nesting_depth=nesting,
        is_constructor=name == "constructor",
        is_static="static" in modifiers,
        is_public=not modifiers & {"private", "protected"} and not name.startswith("#"),
        annotations=tuple(annotations_for(node)),
    )


def url(node: Node | None, constants: dict[str, str]) -> str | None:
    result = literal(node, interpolation=True)
    if result is not None or node is None:
        return result
    if node.type in {"identifier", "member_expression"}:
        name = txt(node)
        return constants.get(name)
    if node.type == "binary_expression" and value(node, "operator") == "+":
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        a, b = url(left, constants), url(right, constants)
        if b is not None:
            return (a if a is not None else "${BASE}") + b
    return None


def http_and_messages(
    node: Node, constants: dict[str, str]
) -> tuple[Endpoint | HttpCall | MessageRef | None, bool]:
    callee = value(node, "function")
    if not callee:
        return None, False
    receiver, _, operation = callee.rpartition(".")
    lib = receiver.rsplit(".", 1)[-1].casefold()
    args = node.child_by_field_name("arguments")
    dataset = args.named_children if args is not None else []
    raw_url = url(dataset[0], constants) if dataset else None
    verb = next((verb for verb in VERBS if verb.lower() == operation.lower()), None)
    if raw_url is not None and verb and lib in ROUTERS:
        return Endpoint(
            method=verb,
            route=normalize_route(raw_url),
            raw_route=raw_url,
            handler=txt(dataset[-1]) if len(dataset) > 1 else None,
            span=span(node),
            framework=lib,
        ), False
    if raw_url is not None and callee in {"fetch", "window.fetch", "globalThis.fetch"}:
        options = txt(dataset[1]) if len(dataset) > 1 else ""
        method: HttpMethod = next(
            (v for v in VERBS if re.search(rf"\bmethod\s*:\s*['\"]{v}['\"]", options)), "GET"
        )
        return HttpCall(
            method=method, route=normalize_route(raw_url), raw=txt(node), span=span(node), client_lib="fetch"
        ), False
    if raw_url is not None and verb and lib in HTTP_OBJECTS:
        library = "angular_httpclient" if lib in {"http", "httpclient"} else lib
        return HttpCall(
            method=verb, route=normalize_route(raw_url), raw=txt(node), span=span(node), client_lib=library
        ), False
    if (
        raw_url
        and any(x in lib for x in ("stomp", "socket", "kafka", "consumer", "producer"))
        and (operation in {"subscribe", "on", "emit", "send", "publish"})
    ):
        tech = "stomp" if "stomp" in lib else "socketio" if "socket" in lib else "kafka"
        return MessageRef(
            direction="consume" if operation in {"subscribe", "on"} else "produce",
            topic=raw_url,
            raw=txt(node),
            span=span(node),
            technology=tech,
        ), False
    unsubscribed = (
        operation == "subscribe"
        and not any(
            parent.type in {"assignment_expression", "variable_declarator"} for parent in ancestors(node)
        )
        and not re.search(r"\btakeUntil(?:Destroyed)?\s*\(", receiver)
    )
    return None, unsubscribed


def extract(path: str, source: bytes, version: str, variant: str) -> SyntaxFile:
    variant, _, next_route = variant.partition(":")
    is_script = variant.startswith("script")
    data = script_source(source) if is_script else source
    grammar = "typescript" if variant in {"ts", "ts-declaration"} else "tsx"
    parser = import_module("tree_sitter_language_pack").get_parser(grammar)
    root = cast("Node", parser.parse(data).root_node)
    nodes = tuple(walk(root))
    types: list[TypeDecl] = []
    functions: list[FunctionDecl] = []
    fields: list[FieldDecl] = []
    imports: list[ImportRef] = []
    signatures: list[SignatureRef] = []
    type_nodes: dict[Node, str] = {}
    class_routes: dict[str, str] = {}
    member_names: dict[str, set[str]] = {}
    endpoints: list[Endpoint] = []
    http_calls: list[HttpCall] = []
    messages: list[MessageRef] = []
    omitted = 0
    unmanaged: list[str] = []
    constants: dict[str, str] = {}
    for node in nodes:
        ref, unknown = extract_import(node, path.endswith(".d.ts"))
        if ref:
            imports.append(ref)
        omitted += unknown
        if node.type in {
            "class_declaration",
            "abstract_class_declaration",
            "interface_declaration",
            "enum_declaration",
        }:
            name = value(node, "name")
            if not name:
                continue
            type_nodes[node] = name
            kind = (
                TypeKind.INTERFACE
                if node.type == "interface_declaration"
                else (TypeKind.ENUM if node.type == "enum_declaration" else TypeKind.CLASS)
            )
            marks = annotations_for(node)
            if "Controller" in marks:
                class_routes[name] = marks["Controller"] or ""
            heritage = next((item for item in node.named_children if item.type == "class_heritage"), None)
            superclass = (
                next(
                    (
                        value(item, "value") or txt(item).removeprefix("extends").strip()
                        for item in heritage.named_children
                        if item.type == "extends_clause"
                    ),
                    None,
                )
                if heritage
                else None
            )
            types.append(
                TypeDecl(
                    name=name,
                    qualified_name=name,
                    kind=kind,
                    span=span(node),
                    annotations=tuple(marks),
                    is_abstract=kind is TypeKind.INTERFACE or node.type == "abstract_class_declaration",
                    superclass=superclass,
                )
            )
            body = node.child_by_field_name("body")
            if body is not None:
                member_names[name] = {
                    value(child, "name")
                    for child in body.named_children
                    if child.type in {"public_field_definition", "property_signature"}
                }
        if node.type in {"variable_declarator", "public_field_definition"}:
            initializer = literal(node.child_by_field_name("value"))
            if initializer is not None and (key := value(node, "name")):
                constants[key] = initializer
                if node.type == "public_field_definition":
                    constants["this." + key] = initializer
    for node in nodes:
        if node.type in FUNCTIONS | {"public_field_definition", "property_signature"}:
            name = decl_name(node)
            if not name:
                continue
            owner = next((type_nodes[parent] for parent in ancestors(node) if parent in type_nodes), None)
            if node.type not in FUNCTIONS:
                fields.append(
                    FieldDecl(
                        name=name,
                        owner_type=owner,
                        type_name=type_name(node, "type"),
                        span=span(node),
                        annotations=tuple(annotations_for(node)),
                    )
                )
                continue
            result = function(node, name, owner, member_names.get(owner or "", set()))
            functions.append(result)
            found_endpoint = False
            if owner is not None and owner in class_routes:
                marks = annotations_for(node)
                for verb in VERBS:
                    decorator = verb.title()
                    if decorator in marks:
                        raw = class_routes[owner].rstrip("/") + "/" + (marks[decorator] or "").lstrip("/")
                        endpoints.append(
                            Endpoint(
                                method=verb,
                                route=normalize_route(raw),
                                raw_route=raw,
                                handler=name,
                                span=span(node),
                                framework="nest",
                            )
                        )
                        found_endpoint = True
            if next_route and node.parent is not None and node.parent.type == "export_statement":
                for method in VERBS:
                    if name == method:
                        endpoints.append(
                            Endpoint(
                                method=method,
                                route=normalize_route(next_route),
                                raw_route=next_route,
                                handler=name,
                                span=span(node),
                                framework="nextjs",
                            )
                        )
                        found_endpoint = True
            if result.is_public and not result.is_constructor:
                signatures.append(
                    SignatureRef(
                        owner_type=owner,
                        name=name,
                        parameter_types=result.parameter_types,
                        return_type=result.return_type,
                        span=result.span,
                        is_endpoint=found_endpoint,
                    )
                )
        elif node.type == "call_expression":
            item, unmanaged_subscription = http_and_messages(node, constants)
            if isinstance(item, Endpoint):
                endpoints.append(item)
            elif isinstance(item, HttpCall):
                http_calls.append(item)
            elif isinstance(item, MessageRef):
                messages.append(item)
            if unmanaged_subscription:
                unmanaged.append(str(node.start_point.row + 1))
    suffix = path.rsplit(".", 1)[-1]
    language = "typescript" if "." + suffix in TS_EXT or is_script else "javascript"
    # The grammar reports an ERROR for the valid TypeScript 'export type *' construct.
    unexpected_errors = any(
        node.is_missing
        or (
            node.type == "ERROR"
            and not (node.parent is not None and re.match(r"export\s+type\s+\*", txt(node.parent)))
        )
        for node in nodes
    )
    return SyntaxFile(
        path=path,
        blob=hashlib.sha256(source).hexdigest(),
        language=language,
        tier=Tier.PRECISE,
        plugin_id="typescript",
        plugin_version=version,
        capabilities=frozenset(Capability),
        imports=tuple(imports),
        omitted_imports=omitted,
        types=tuple(types),
        fields=tuple(fields),
        functions=tuple(functions),
        signatures=tuple(signatures),
        comments=tuple(span(n) for n in nodes if n.type == "comment"),
        type_refs=tuple(sorted({txt(n) for n in nodes if n.type == "type_identifier" and txt(n)})),
        identifiers={
            IdentKind.CLASS: tuple(t.name for t in types),
            IdentKind.METHOD: tuple(f.name for f in functions),
        },
        endpoints=tuple(endpoints),
        http_calls=tuple(http_calls),
        messages=tuple(messages),
        raw_facts={"rxjs_unmanaged_subscriptions": tuple(unmanaged)} if unmanaged else {},
        has_syntax_errors=unexpected_errors,
    )
