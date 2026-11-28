"""Kotlin AST facts using the bundled tree-sitter grammar."""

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

TYPES = frozenset({"class_declaration", "object_declaration", "companion_object"})
VERBS: tuple[HttpMethod, ...] = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")
STRUCTURAL = frozenset(
    {
        "if_expression",
        "when_expression",
        "for_statement",
        "while_statement",
        "do_while_statement",
        "catch_block",
    }
)
LISTENERS = {"KafkaListener": "kafka", "JmsListener": "jms", "RabbitListener": "rabbitmq", "SendTo": "spring"}


def text(node: Node | None) -> str:
    return node.text.decode("utf-8", errors="replace") if node is not None and node.text is not None else ""


def span(node: Node) -> LineSpan:
    return LineSpan(
        start_line=node.start_point.row + 1,
        end_line=node.end_point.row + 1,
        start_col=node.start_point.column,
        end_col=node.end_point.column,
    )


def children(node: Node | None, kinds: set[str] | frozenset[str]) -> tuple[Node, ...]:
    return tuple(child for child in node.named_children if child.type in kinds) if node is not None else ()


def first(node: Node, *kinds: str) -> Node | None:
    return next((item for item in node.named_children if item.type in kinds), None)


def walk(root: Node) -> Iterator[Node]:
    queue = [root]
    while queue:
        node = queue.pop()
        yield node
        queue.extend(reversed(node.named_children))


def strings(node: Node, constants: dict[str, str]) -> tuple[str, ...]:
    values = []
    for item in walk(node):
        if item.type == "value_argument":
            arg = item.named_children[-1] if item.named_children else None
            if arg is None:
                continue
            raw = text(arg)
            if arg.type == "string_literal" and len(raw) > 1:
                values.append(raw[1:-1])
            elif raw in constants:
                values.append(constants[raw])
    return tuple(values)


def marks(node: Node) -> dict[str, Node]:
    modifier = first(node, "modifiers")
    result = {}
    if modifier:
        for annotation in children(modifier, {"annotation"}):
            declaration = next((part for part in walk(annotation) if part.type == "user_type"), None)
            name = text(declaration).rsplit(".", 1)[-1]
            if name:
                result[name] = annotation
    return result


def cognitive(body: Node, name: str) -> tuple[int, int]:
    counter = CognitiveCounter()

    def visit(node: Node, else_if: bool = False) -> None:
        if node.type in {"conjunction_expression", "disjunction_expression"} and (
            node.parent is None or node.parent.type != node.type
        ):
            counter.logical_sequence((node.type,))
        if node.type == "jump_expression" and re.match(r"(?:break|continue)@", text(node)):
            counter.jump()
        if (
            node.type == "call_expression"
            and node.named_children
            and text(node.named_children[0]) in {name, "this." + name}
        ):
            counter.recursion()
        structural = node.type in STRUCTURAL
        if structural:
            counter.hybrid() if else_if else counter.structural()
        nested = structural or node.type in {"lambda_literal", "anonymous_function"}
        if nested:
            counter.enter()
        alt = node.child_by_field_name("alternative")
        for child in node.named_children:
            if child != alt:
                visit(child)
        if nested:
            counter.leave()
        if alt is not None:
            nested_if = first(alt, "if_expression")
            if nested_if is not None:
                visit(nested_if, True)
            else:
                counter.hybrid()
                counter.enter()
                visit(alt)
                counter.leave()

    visit(body)
    return counter.total, counter.max_nesting


def describe_method(node: Node, owner: str | None, members: set[str], peers: set[str]) -> FunctionDecl:
    name = text(first(node, "simple_identifier"))
    parameter_list = first(node, "function_value_parameters")
    parameters = (
        tuple(
            text(first(param, "user_type", "nullable_type", "function_type")) or "unknown"
            for param in parameter_list.named_children
            if param.type == "parameter"
        )
        if parameter_list
        else ()
    )
    body = first(node, "function_body")
    returns = text(first(node, "user_type", "nullable_type", "function_type")) or None
    accessed, internal, foreign = set(), set(), set()
    score = nesting = None
    if body is not None:
        score, nesting = cognitive(body, name)
        for child in walk(body):
            if (
                child.type == "simple_identifier"
                and text(child) in members
                and (child.parent is None or child.parent.type != "navigation_suffix")
            ):
                accessed.add(text(child))
            if child.type == "navigation_expression" and text(child).startswith("this."):
                member = text(child).split(".", 1)[1]
                if member in members:
                    accessed.add(member)
            if child.type == "call_expression" and child.named_children:
                target = text(child.named_children[0])
                if target.removeprefix("this.") in peers:
                    internal.add(target.removeprefix("this."))
                elif "." in target:
                    foreign.add(target)
    return FunctionDecl(
        name=name,
        owner_type=owner,
        signature=f"{name}({', '.join(parameters)})",
        parameter_types=parameters,
        return_type=returns,
        span=span(node),
        cognitive=score,
        nesting_depth=nesting,
        field_accesses=tuple(sorted(accessed)),
        intra_calls=tuple(sorted(internal)),
        foreign_calls=tuple(sorted(foreign)),
        annotations=tuple(marks(node)),
        is_public=not bool(re.search(r"\b(private|protected|internal)\b", text(first(node, "modifiers")))),
    )


def route_map(anns: dict[str, Node], constants: dict[str, str]) -> Iterator[tuple[HttpMethod, str]]:
    for name, node in anns.items():
        if name == "RequestMapping":
            methods = tuple(method for method in VERBS if "RequestMethod." + method in text(node))
            for method in methods or ("ANY",):
                for path in strings(node, constants) or ("",):
                    yield method, path
        else:
            for method in VERBS:
                if name == method.title() + "Mapping":
                    for path in strings(node, constants) or ("",):
                        yield method, path


def extract(path: str, source: bytes, version: str) -> SyntaxFile:
    parser = import_module("tree_sitter_language_pack").get_parser("kotlin")
    root = cast("Node", parser.parse(source).root_node)
    nodes = tuple(walk(root))
    header = first(root, "package_header")
    package = text(first(header, "identifier")) if header else ""
    imports = []
    for node in nodes:
        if node.type == "import_header":
            spec = text(first(node, "identifier"))
            wildcard = first(node, "wildcard_import") is not None
            if spec:
                imports.append(
                    ImportRef(
                        raw=text(node),
                        specifier=spec + (".*" if wildcard else ""),
                        kind="wildcard" if wildcard else "standard",
                        span=span(node),
                    )
                )
    constants = {}
    for node in nodes:
        if node.type == "property_declaration" and "const" in text(first(node, "modifiers")):
            declaration = first(node, "variable_declaration")
            name = text(first(declaration, "simple_identifier")) if declaration else ""
            value = text(first(node, "string_literal"))
            if name and len(value) > 1:
                constants[name] = value[1:-1]
    declarations: dict[Node, str] = {}
    type_nodes = []
    functions = []
    fields: list[FieldDecl] = []
    signatures: list[SignatureRef] = []
    endpoints: list[Endpoint] = []
    clients: list[HttpCall] = []
    messages: list[MessageRef] = []
    members: dict[str, set[str]] = {}
    methods: dict[str, set[str]] = {}
    owners: dict[str, dict[str, Node]] = {}

    def owning_scope(node: Node) -> str | None:
        owner = node.parent
        while owner is not None:
            if owner in declarations:
                return declarations[owner]
            owner = owner.parent
        return None

    for node in nodes:
        if node.type not in TYPES:
            continue
        name = text(first(node, "type_identifier", "simple_identifier")) or (
            "Companion" if node.type == "companion_object" else ""
        )
        if not name:
            continue
        parent = owning_scope(node) or package
        qual = f"{parent}.{name}" if parent else name
        declarations[node] = qual
        prefix = text(node).partition(name)[0]
        kind = (
            TypeKind.OBJECT
            if node.type != "class_declaration"
            else TypeKind.INTERFACE
            if "interface" in prefix
            else TypeKind.ENUM
            if "enum" in prefix
            else TypeKind.CLASS
        )
        delegations = tuple(text(item).split("(", 1)[0] for item in children(node, {"delegation_specifier"}))
        raw_modifiers = text(first(node, "modifiers"))
        owners[qual] = marks(node)
        type_nodes.append(
            TypeDecl(
                name=name,
                qualified_name=qual,
                kind=kind,
                span=span(node),
                annotations=tuple(owners[qual]),
                is_abstract=kind is TypeKind.INTERFACE or "abstract" in raw_modifiers,
                superclass=delegations[0] if delegations else None,
                interfaces=delegations[1:],
                is_public="private" not in raw_modifiers,
            )
        )
        constructor = first(node, "primary_constructor")
        body = first(node, "class_body", "enum_class_body")
        candidates = list(children(body, {"property_declaration"})) if body else []
        if constructor:
            candidates.extend(
                part
                for part in children(constructor, {"class_parameter"})
                if first(part, "binding_pattern_kind") is not None
            )
        members[qual] = set()
        methods[qual] = {
            text(first(method, "simple_identifier")) for method in children(body, {"function_declaration"})
        }
        for candidate in candidates:
            variable = first(candidate, "variable_declaration") or candidate
            key = text(first(variable, "simple_identifier"))
            if key:
                members[qual].add(key)
                fields.append(
                    FieldDecl(
                        name=key,
                        owner_type=qual,
                        span=span(candidate),
                        type_name=text(first(variable, "user_type", "nullable_type")) or None,
                        annotations=tuple(marks(candidate)),
                    )
                )
    for node in nodes:
        if node.type != "function_declaration" or not text(first(node, "simple_identifier")):
            continue
        owner = owning_scope(node)
        info = describe_method(node, owner, members.get(owner or "", set()), methods.get(owner or "", set()))
        functions.append(info)
        class_marks, method_marks = owners.get(owner or "", {}), marks(node)
        prefix_annotation = class_marks.get("RequestMapping") or class_marks.get("FeignClient")
        prefixes = (strings(prefix_annotation, constants) or ("",)) if prefix_annotation else ("",)
        detected = False
        for method, route in route_map(method_marks, constants):
            for prefix in prefixes:
                raw = prefix.rstrip("/") + "/" + route.lstrip("/")
                if "FeignClient" in class_marks:
                    clients.append(
                        HttpCall(
                            method=method,
                            route=normalize_route(raw),
                            raw=raw,
                            span=span(node),
                            client_lib="feign",
                        )
                    )
                elif {"RestController", "Controller", "RequestMapping"} & class_marks.keys():
                    endpoints.append(
                        Endpoint(
                            method=method,
                            route=normalize_route(raw),
                            raw_route=raw,
                            handler=info.name,
                            span=span(node),
                            framework="spring",
                        )
                    )
                    detected = True
        for annotation, mark in method_marks.items():
            if annotation in LISTENERS:
                messages.extend(
                    MessageRef(
                        direction="produce" if annotation == "SendTo" else "consume",
                        topic=topic,
                        technology=LISTENERS[annotation],
                        raw=text(mark),
                        span=span(mark),
                    )
                    for topic in strings(mark, constants)
                )
        field_types = {entry.name: entry.type_name or "" for entry in fields if entry.owner_type == owner}
        body = first(node, "function_body")
        for call in walk(body) if body is not None else ():
            if call.type != "call_expression" or not call.named_children:
                continue
            target = text(call.named_children[0])
            receiver, _, operation = target.rpartition(".")
            suffix = first(call, "call_suffix")
            arguments = strings(suffix, constants) if suffix is not None else ()
            if not arguments:
                continue
            receiver_kind = (receiver + " " + field_types.get(receiver.removeprefix("this."), "")).casefold()
            if "resttemplate" in receiver_kind or "webclient" in receiver_kind:
                verb: HttpMethod = next((v for v in VERBS if operation.lower().startswith(v.lower())), "ANY")
                library = "resttemplate" if "resttemplate" in receiver_kind else "webclient"
                clients.append(
                    HttpCall(
                        method=verb,
                        route=normalize_route(arguments[0]),
                        raw=text(call),
                        span=span(call),
                        client_lib=library,
                    )
                )
            elif operation in {"send", "convertAndSend", "publish"}:
                technology = next(
                    (tech for tech in ("kafka", "jms", "rabbitmq", "stomp") if tech in receiver_kind), None
                )
                if technology:
                    messages.append(
                        MessageRef(
                            direction="produce",
                            topic=arguments[0],
                            raw=text(call),
                            span=span(call),
                            technology=technology,
                        )
                    )
        if info.is_public:
            signatures.append(
                SignatureRef(
                    owner_type=owner,
                    name=info.name,
                    parameter_types=info.parameter_types,
                    return_type=info.return_type,
                    span=info.span,
                    is_endpoint=detected,
                )
            )
    type_refs: dict[str, str] = {}
    for node in nodes:
        if node.type == "type_identifier" and text(node):
            type_refs.setdefault(text(node), str(node.start_point.row + 1))
    return SyntaxFile(
        path=path,
        blob=hashlib.sha256(source).hexdigest(),
        language="kotlin",
        tier=Tier.PRECISE,
        plugin_id="kotlin",
        plugin_version=version,
        package=package or None,
        capabilities=frozenset(Capability),
        types=tuple(type_nodes),
        functions=tuple(functions),
        fields=tuple(fields),
        imports=tuple(imports),
        type_refs=tuple(sorted(type_refs)),
        identifiers={
            IdentKind.CLASS: tuple(item.name for item in type_nodes),
            IdentKind.METHOD: tuple(item.name for item in functions),
        },
        endpoints=tuple(endpoints),
        http_calls=tuple(clients),
        messages=tuple(messages),
        signatures=tuple(signatures),
        raw_facts={f"type_ref_line:{name}": (line,) for name, line in sorted(type_refs.items())},
        comments=tuple(span(node) for node in nodes if node.type in {"line_comment", "multiline_comment"}),
        has_syntax_errors=any(node.type == "ERROR" for node in nodes),
    )
