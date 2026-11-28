"""Go declarations, receivers and framework facts from tree-sitter."""

from __future__ import annotations

import hashlib
import json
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

FUNCTION = frozenset({"function_declaration", "method_declaration", "method_elem", "func_literal"})
STRUCTURAL = frozenset(
    {
        "if_statement",
        "for_statement",
        "expression_switch_statement",
        "type_switch_statement",
        "select_statement",
    }
)
VERBS: tuple[HttpMethod, ...] = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")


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


def literal(node: Node | None, constants: dict[str, str]) -> str | None:
    if node is None:
        return None
    if node.type == "identifier":
        return constants.get(txt(node))
    if node.type == "raw_string_literal":
        return txt(node)[1:-1]
    if node.type == "interpreted_string_literal":
        raw = txt(node)
        try:
            decoded = json.loads(raw)
        except ValueError:
            return raw[1:-1]
        return decoded if isinstance(decoded, str) else None
    return None


def score(root: Node, name: str, receiver: str) -> tuple[int, int]:
    counter = CognitiveCounter()

    def visit(node: Node, else_if: bool = False) -> None:
        if node.type == "binary_expression":
            operator = value(node, "operator")
            if operator in {"&&", "||"} and (
                node.parent is None or value(node.parent, "operator") != operator
            ):
                counter.logical_sequence((operator,))
        if node.type in {"break_statement", "continue_statement", "goto_statement"} and node.named_children:
            counter.jump()
        if node.type == "call_expression" and value(node, "function") in {name, f"{receiver}.{name}"}:
            counter.recursion()
        structural = node.type in STRUCTURAL
        if structural:
            counter.hybrid() if else_if else counter.structural()
        nested = structural or node.type == "func_literal"
        if nested:
            counter.enter()
        alternate = node.child_by_field_name("alternative")
        for child in node.named_children:
            if child != alternate:
                visit(child)
        if nested:
            counter.leave()
        if alternate is not None:
            if alternate.type == "if_statement":
                visit(alternate, else_if=True)
            else:
                counter.hybrid()
                counter.enter()
                visit(alternate)
                counter.leave()

    visit(root)
    return counter.total, counter.max_nesting


def receiver_of(node: Node) -> tuple[str, str]:
    ref = node.child_by_field_name("receiver")
    if ref is not None and ref.named_children:
        item = ref.named_children[0]
        name = value(item, "type").lstrip("*").split("[", 1)[0]
        return value(item, "name"), name
    return "", ""


def function(node: Node, owner: str | None, receiver: str) -> FunctionDecl:
    name = value(node, "name")
    arguments = node.child_by_field_name("parameters")
    params = (
        tuple(value(arg, "type") for arg in arguments.named_children if value(arg, "type"))
        if arguments
        else ()
    )
    access: set[str] = set()
    intra: set[str] = set()
    foreign: set[str] = set()
    cognitive = nesting = None
    body = node.child_by_field_name("body")
    if body is not None:
        cognitive, nesting = score(body, name, receiver)
        for part in walk(body):
            if (
                part.type == "selector_expression"
                and receiver
                and value(part, "operand") == receiver
                and (part.parent is None or part.parent.type != "call_expression")
            ):
                access.add(value(part, "field"))
            if part.type == "call_expression":
                callee = value(part, "function")
                if receiver and callee.startswith(receiver + ".") and callee.count(".") == 1:
                    intra.add(callee.rsplit(".", 1)[-1])
                elif "." in callee:
                    foreign.add(callee)
    return FunctionDecl(
        name=name,
        owner_type=owner,
        signature=f"{name}({', '.join(params)})",
        parameter_types=params,
        return_type=value(node, "result") or None,
        span=span(node),
        cognitive=cognitive,
        nesting_depth=nesting,
        field_accesses=tuple(sorted(access - {""})),
        intra_calls=tuple(sorted(intra)),
        foreign_calls=tuple(sorted(foreign)),
        is_public=name[:1].isupper(),
    )


def route_facts(
    root: Node, aliases: dict[str, str], constants: dict[str, str]
) -> Iterator[Endpoint | HttpCall | MessageRef]:
    groups: dict[str, tuple[str, str]] = {}
    routers = {"gin": "gin", "echo": "echo", "chi": "chi", "mux": "gorilla/mux", "http": "net/http"}
    for node in walk(root):
        if node.type in {"short_var_declaration", "assignment_statement"}:
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if left is not None and right is not None and left.named_children and right.named_children:
                name = txt(left.named_children[0])
                call = right.named_children[0]
                callee, _, method = value(call, "function").rpartition(".")
                arguments = call.child_by_field_name("arguments")
                if (
                    method in {"Group", "PathPrefix"}
                    and callee in groups
                    and arguments
                    and arguments.named_children
                ):
                    value_text = literal(arguments.named_children[0], constants)
                    if value_text is not None:
                        prefix, framework = groups[callee]
                        groups[name] = (prefix.rstrip("/") + "/" + value_text.lstrip("/"), framework)
                elif method in {"New", "Default", "NewRouter", "NewServeMux"} and callee in routers:
                    groups[name] = ("", routers[callee])
        if node.type != "call_expression":
            continue
        callee, _, method = value(node, "function").rpartition(".")
        arguments = node.child_by_field_name("arguments")
        if arguments is None or not arguments.named_children:
            continue
        first = literal(arguments.named_children[0], constants)
        library = aliases.get(callee, callee)
        verb = next((item for item in VERBS if item == method.upper()), None)
        if first is not None and (
            (method in {"Handle", "HandleFunc"} and library == "net/http")
            or (callee in groups and (verb or method in {"Handle", "HandleFunc"}))
        ):
            prefix, framework = groups.get(callee, ("", "net/http"))
            prefix_verb, gap, route = first.partition(" ")
            actual: HttpMethod = (
                next((item for item in VERBS if item == prefix_verb), verb or "ANY")
                if gap
                else (verb or "ANY")
            )
            raw = prefix.rstrip("/") + "/" + (route if gap else first).lstrip("/")
            handler = txt(arguments.named_children[1]) if len(arguments.named_children) > 1 else None
            yield Endpoint(
                method=actual,
                route=normalize_route(raw),
                raw_route=raw,
                handler=handler,
                span=span(node),
                framework=framework,
            )
        elif library == "net/http":
            if method in {"NewRequest", "NewRequestWithContext"}:
                shift = 1 if method == "NewRequestWithContext" else 0
                if len(arguments.named_children) <= shift + 1:
                    continue
                method_raw = (
                    literal(arguments.named_children[shift], constants)
                    or txt(arguments.named_children[shift]).split("Method")[-1].upper()
                )
                first = literal(arguments.named_children[shift + 1], constants)
                verb = next((item for item in VERBS if item == method_raw), None)
            if first is not None and verb:
                yield HttpCall(
                    method=verb,
                    route=normalize_route(first),
                    raw=txt(node),
                    span=span(node),
                    client_lib="net/http",
                )
        elif first and method in {"Publish", "Subscribe", "QueueSubscribe", "SendMessage", "Consume"}:
            tech = (
                "nats"
                if "nats" in library
                else "kafka"
                if any(mark in library for mark in ("kafka", "sarama"))
                else None
            )
            if tech:
                yield MessageRef(
                    direction="consume" if "Subscribe" in method or method == "Consume" else "produce",
                    topic=first,
                    raw=txt(node),
                    span=span(node),
                    technology=tech,
                )


def extract(path: str, source: bytes, version: str) -> SyntaxFile:
    parser = import_module("tree_sitter_language_pack").get_parser("go")
    root = cast("Node", parser.parse(source).root_node)
    nodes = tuple(walk(root))
    package = next(
        (
            txt(node.named_children[0])
            for node in nodes
            if node.type == "package_clause" and node.named_children
        ),
        "",
    )
    aliases: dict[str, str] = {}
    imports = []
    types = []
    fields: list[FieldDecl] = []
    functions: list[FunctionDecl] = []
    constants: dict[str, str] = {}
    for node in nodes:
        if node.type == "import_spec":
            spec = literal(node.child_by_field_name("path"), constants)
            if spec:
                aliases[value(node, "name") or spec.rsplit("/", 1)[-1]] = spec
                imports.append(ImportRef(raw=txt(node), specifier=spec, span=span(node)))
        elif node.type == "const_spec":
            values = node.child_by_field_name("value")
            if values is not None and values.named_children:
                item = literal(values.named_children[0], constants)
                if item is not None:
                    constants[value(node, "name")] = item
        elif node.type == "type_spec":
            kind = node.child_by_field_name("type")
            name = value(node, "name")
            if kind is None or not name or kind.type not in {"struct_type", "interface_type"}:
                continue
            qualified = f"{package}.{name}" if package else name
            types.append(
                TypeDecl(
                    name=name,
                    qualified_name=qualified,
                    kind=TypeKind.STRUCT if kind.type == "struct_type" else TypeKind.INTERFACE,
                    span=span(node),
                    is_public=name[0].isupper(),
                    is_abstract=kind.type == "interface_type",
                )
            )
            for child in walk(kind):
                fname = value(child, "name")
                if child.type == "field_declaration" and fname:
                    fields.append(
                        FieldDecl(
                            name=fname, owner_type=qualified, type_name=value(child, "type"), span=span(child)
                        )
                    )
                elif child.type == "method_elem" and fname:
                    functions.append(function(child, qualified, ""))
        elif node.type in {"function_declaration", "method_declaration"} and value(node, "name"):
            receiver, typename = receiver_of(node)
            owner = f"{package}.{typename}" if package and typename else typename or None
            functions.append(function(node, owner, receiver))
    routes = tuple(route_facts(root, aliases, constants))
    endpoints = tuple(item for item in routes if isinstance(item, Endpoint))
    handlers = {item.handler for item in endpoints}
    return SyntaxFile(
        path=path,
        blob=hashlib.sha256(source).hexdigest(),
        tier=Tier.PRECISE,
        language="go",
        plugin_id="go",
        plugin_version=version,
        package=package or None,
        capabilities=frozenset(Capability),
        imports=tuple(imports),
        types=tuple(types),
        functions=tuple(functions),
        fields=tuple(fields),
        endpoints=endpoints,
        signatures=tuple(
            SignatureRef(
                name=item.name,
                owner_type=item.owner_type,
                parameter_types=item.parameter_types,
                return_type=item.return_type,
                span=item.span,
                is_endpoint=item.name in handlers,
            )
            for item in functions
            if item.is_public or item.name in handlers
        ),
        http_calls=tuple(item for item in routes if isinstance(item, HttpCall)),
        messages=tuple(item for item in routes if isinstance(item, MessageRef)),
        identifiers={
            IdentKind.CLASS: tuple(item.name for item in types),
            IdentKind.METHOD: tuple(item.name for item in functions),
        },
        type_refs=tuple(
            sorted({txt(node) for node in nodes if node.type == "type_identifier" and txt(node)})
        ),
        comments=tuple(span(node) for node in nodes if node.type == "comment"),
        has_syntax_errors=root.has_error,
    )
