"""Pure Java syntax extraction from the locked tree-sitter grammar."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Iterator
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
    ImportKind,
    ImportRef,
    SignatureRef,
    SyntaxFile,
    TypeDecl,
    TypeKind,
)

if TYPE_CHECKING:
    from tree_sitter import Node  # type: ignore[import-not-found, unused-ignore]

TYPE_KINDS = {
    "class_declaration": TypeKind.CLASS,
    "interface_declaration": TypeKind.INTERFACE,
    "enum_declaration": TypeKind.ENUM,
    "record_declaration": TypeKind.RECORD,
    "annotation_type_declaration": TypeKind.ANNOTATION,
}
METHODS = frozenset({"method_declaration", "constructor_declaration", "compact_constructor_declaration"})
COMMENTS = frozenset({"line_comment", "block_comment"})
STRUCTURAL = frozenset(
    {
        "if_statement",
        "ternary_expression",
        "switch_expression",
        "switch_statement",
        "for_statement",
        "enhanced_for_statement",
        "while_statement",
        "do_statement",
        "catch_clause",
    }
)
VERBS: tuple[HttpMethod, ...] = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")
LISTENERS = {
    "KafkaListener": ("kafka", "topics"),
    "JmsListener": ("jms", "destination"),
    "RabbitListener": ("rabbitmq", "queues"),
    "MessageMapping": ("stomp", "value"),
}
SEND = frozenset({"send", "convertAndSend", "convertAndSendToUser", "publish", "sendToTopic"})


def text(node: Node | None) -> str:
    if node is None or node.text is None:
        return ""
    return node.text.decode("utf-8", errors="replace")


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


def children(node: Node | None, types: Iterable[str]) -> tuple[Node, ...]:
    return tuple(child for child in node.named_children if child.type in types) if node else ()


def field(node: Node, name: str) -> str:
    return text(node.child_by_field_name(name))


def annotation_map(node: Node | None) -> dict[str, Node]:
    if node is None:
        return {}
    modifiers = next(iter(children(node, {"modifiers"})), None)
    return {
        field(annotation, "name").rsplit(".", 1)[-1]: annotation
        for annotation in children(modifiers, {"annotation", "marker_annotation"})
    }


def modifiers(node: Node) -> set[str]:
    return {part.type for m in children(node, {"modifiers"}) for part in m.children if not part.is_named}


def string_value(node: Node, constants: dict[str, str]) -> str | None:
    if node.type == "string_literal":
        return text(node)[1:-1]
    if node.type in {"identifier", "field_access"}:
        return constants.get(text(node).rsplit(".", 1)[-1])
    if node.type == "binary_expression" and field(node, "operator") == "+":
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        if left is not None and right is not None:
            a, b = string_value(left, constants), string_value(right, constants)
            if a is not None and b is not None:
                return a + b
    return None


def annotation_values(node: Node, constants: dict[str, str], keys: tuple[str, ...]) -> tuple[str, ...]:
    arguments = node.child_by_field_name("arguments")
    if arguments is None:
        return ()
    values: list[str] = []
    for part in arguments.named_children:
        node_value = part
        if part.type == "element_value_pair":
            if field(part, "key") not in keys:
                continue
            value = part.child_by_field_name("value")
            if value is None:
                continue
            node_value = value
        elif "value" not in keys:
            continue
        candidates = node_value.named_children if "initializer" in node_value.type else [node_value]
        values.extend(
            resolved for item in candidates if (resolved := string_value(item, constants)) is not None
        )
    return tuple(values)


def cognitive(body: Node, method: str) -> tuple[int, int]:
    counter = CognitiveCounter()

    def visit(node: Node, else_if: bool = False, logical_parent: bool = False) -> None:
        kind = node.type
        if kind == "binary_expression" and field(node, "operator") in {"&&", "||"}:
            if not logical_parent:

                def operators(part: Node) -> Iterator[str]:
                    operator = field(part, "operator")
                    if part.type == "binary_expression" and operator in {"&&", "||"}:
                        subj = part.child_by_field_name("left")
                        if subj is not None:
                            yield from operators(subj)
                        yield operator
                        subj = part.child_by_field_name("right")
                        if subj is not None:
                            yield from operators(subj)

                counter.logical_sequence(tuple(operators(node)))
            for child in node.named_children:
                visit(child, logical_parent=True)
            return
        if kind in STRUCTURAL:
            if else_if:
                counter.hybrid()
            else:
                counter.structural()
            alternate = node.child_by_field_name("alternative")
            condition = node.child_by_field_name("condition")
            if condition is not None:
                visit(condition)
            counter.enter()
            for child in node.named_children:
                if child != condition and child != alternate:
                    visit(child)
            counter.leave()
            if alternate is not None:
                if alternate.type == "if_statement":
                    visit(alternate, else_if=True)
                else:
                    counter.hybrid()
                    counter.enter()
                    visit(alternate)
                    counter.leave()
            return
        if kind in {"break_statement", "continue_statement"} and node.named_children:
            counter.jump()
        if (
            kind == "method_invocation"
            and field(node, "name") == method
            and field(node, "object") in {"", "this"}
        ):
            counter.recursion()
        nested = kind == "lambda_expression" or kind in METHODS
        if nested:
            counter.enter()
        for child in node.named_children:
            visit(child)
        if nested:
            counter.leave()

    visit(body)
    return counter.total, counter.max_nesting


def declarations(owner: Node, qualified: str) -> tuple[FieldDecl, ...]:
    body = owner.child_by_field_name("body")
    result = []
    for declaration in children(body, {"field_declaration", "constant_declaration"}):
        for var in children(declaration, {"variable_declarator"}):
            name = field(var, "name")
            if name:
                result.append(
                    FieldDecl(
                        name=name,
                        owner_type=qualified,
                        type_name=field(declaration, "type") or None,
                        span=span(var),
                        annotations=tuple(annotation_map(declaration)),
                        is_static="static" in modifiers(declaration)
                        or declaration.type == "constant_declaration",
                    )
                )
    for component in children(owner.child_by_field_name("parameters"), {"formal_parameter"}):
        name = field(component, "name")
        if name:
            result.append(
                FieldDecl(
                    name=name,
                    owner_type=qualified,
                    type_name=field(component, "type") or None,
                    span=span(component),
                    annotations=tuple(annotation_map(component)),
                )
            )
    return tuple(result)


def function(method: Node, owner: str, fields: set[str], method_names: set[str]) -> FunctionDecl | None:
    name = field(method, "name")
    if not name:
        return None
    params = method.child_by_field_name("parameters")
    parameters = tuple(
        field(param, "type") or text(param.named_children[0])
        for param in children(params, {"formal_parameter", "spread_parameter"})
        if param.named_children
    )
    returns = field(method, "type") or None
    body = method.child_by_field_name("body")
    accessible: set[str] = set()
    intra: set[str] = set()
    foreign: set[str] = set()
    complexity = nesting = None
    if body is not None:
        nodes = tuple(walk(body))
        shadowed = {field(param, "name") for param in params.named_children} if params else set()
        shadowed.update(field(node, "name") for node in nodes if node.type == "variable_declarator")
        for node in nodes:
            if node.type == "field_access" and field(node, "object") == "this":
                member = field(node, "field")
                if member in fields:
                    accessible.add(member)
            if node.type == "identifier" and text(node) in fields - shadowed:
                parent = node.parent
                if (
                    parent is not None
                    and node != parent.child_by_field_name("name")
                    and (parent.type != "field_access" or node != parent.child_by_field_name("field"))
                ):
                    accessible.add(text(node))
            if node.type == "method_invocation":
                receiver, call = field(node, "object"), field(node, "name")
                if receiver in {"", "this"} and call in method_names:
                    intra.add(call)
                elif receiver and receiver != "this":
                    foreign.add(receiver + "." + call)
        complexity, nesting = cognitive(body, name)
    marks = modifiers(method)
    props = {"public", "protected", "private"}
    return FunctionDecl(
        name=name,
        owner_type=owner,
        signature=f"{name}({', '.join(parameters)})",
        parameter_types=parameters,
        return_type=returns,
        span=span(method),
        cognitive=complexity,
        nesting_depth=nesting,
        field_accesses=tuple(sorted(accessible)),
        intra_calls=tuple(sorted(intra)),
        foreign_calls=tuple(sorted(foreign)),
        annotations=tuple(annotation_map(method)),
        is_constructor=method.type != "method_declaration",
        is_accessor=bool(re.fullmatch(r"(?:get|set|is)[A-Z]\w*", name))
        and (
            body is not None
            and len(body.named_children) == 1
            and not foreign
            and not intra
            and complexity == 0
        ),
        is_public="public" in marks
        or (not (marks & props) and method.parent is not None and method.parent.type == "interface_body"),
        is_static="static" in marks,
    )


def route_prefix(class_annotations: dict[str, Node], constants: dict[str, str]) -> tuple[str, ...]:
    for name in ("RequestMapping", "Path", "FeignClient"):
        if name in class_annotations:
            routes = annotation_values(
                class_annotations[name],
                constants,
                ("path",) if name == "FeignClient" else ("path", "value"),
            )
            return routes or ("",)
    return ("",)


def method_routes(
    anns: dict[str, Node], constants: dict[str, str]
) -> Iterator[tuple[HttpMethod, str, str, Node]]:
    for name, node in anns.items():
        for verb in VERBS:
            if name in {verb, verb.title() + "Mapping"}:
                route = anns.get("Path", node)
                for value in annotation_values(route, constants, ("path", "value")) or ("",):
                    yield verb, value, "jaxrs" if name == verb else "spring", node
        if name == "RequestMapping":
            verbs = tuple(verb for verb in VERBS if f"RequestMethod.{verb}" in text(node))
            choices: tuple[HttpMethod, ...] = verbs or ("ANY",)
            for verb in choices:
                for value in annotation_values(node, constants, ("path", "value")) or ("",):
                    yield verb, value, "spring", node


def receiver_technology(receiver: str, fields: dict[str, str]) -> str | None:
    value = (receiver + " " + fields.get(receiver.removeprefix("this."), "")).casefold()
    technologies = {
        "resttemplate": "resttemplate",
        "webclient": "webclient",
        "kafka": "kafka",
        "jms": "jms",
        "rabbit": "rabbitmq",
        "simp": "stomp",
        "websocket": "websocket",
    }
    return next((tech for marker, tech in technologies.items() if marker in value), None)


def calls(node: Node, constants: dict[str, str], fields: dict[str, str]) -> Iterator[HttpCall | MessageRef]:
    for call in walk(node):
        if call.type != "method_invocation":
            continue
        receiver, operation = field(call, "object"), field(call, "name")
        args = call.child_by_field_name("arguments")
        if args is None or not args.named_children:
            continue
        tech = receiver_technology(receiver, fields)
        value = string_value(args.named_children[0], constants)
        if tech is None or value is None:
            continue
        if tech in {"resttemplate", "webclient"}:
            default_verb: HttpMethod = next(
                (v for v in VERBS if operation.lower().startswith(v.lower())), "ANY"
            )
            if operation in {"exchange", "uri"}:
                nearby = text(call)
                default_verb = next(
                    (v for v in VERBS if f"HttpMethod.{v}" in nearby or f".{v.lower()}()" in nearby), "ANY"
                )
            yield HttpCall(
                method=default_verb,
                route=normalize_route(value),
                raw=text(call),
                span=span(call),
                client_lib=tech,
            )
        elif operation in SEND:
            yield MessageRef(
                direction="produce", topic=value, raw=text(call), span=span(call), technology=tech
            )


def extract(path: str, source: bytes, version: str) -> SyntaxFile:
    # The pack bundles the Java grammar inside the hash-locked analysis extra.
    parser = import_module("tree_sitter_language_pack").get_parser("java")
    root = cast("Node", parser.parse(source).root_node)
    nodes = tuple(walk(root))
    package = next(
        (
            text(n).removeprefix("package").strip(" ;\r\n\t")
            for n in root.named_children
            if n.type == "package_declaration"
        ),
        None,
    )
    imports = []
    for node in children(root, {"import_declaration"}):
        raw = text(node)
        specifier = re.sub(r"\s+", "", re.sub(r"^import\s+(?:static\s+)?", "", raw)).removesuffix(";")
        if specifier:
            import_kind: ImportKind = (
                "static"
                if re.match(r"import\s+static\s+", raw)
                else ("wildcard" if specifier.endswith(".*") else "standard")
            )
            imports.append(
                ImportRef(raw=" ".join(raw.split()), specifier=specifier, kind=import_kind, span=span(node))
            )

    constants: dict[str, str] = {}
    for node in nodes:
        if (
            node.type == "variable_declarator"
            and node.parent is not None
            and "final" in modifiers(node.parent)
        ):
            value = node.child_by_field_name("value")
            if value is not None and (value_text := string_value(value, constants)) is not None:
                constants[field(node, "name")] = value_text
    types: list[TypeDecl] = []
    functions: list[FunctionDecl] = []
    fields: list[FieldDecl] = []
    endpoints: list[Endpoint] = []
    clients: list[HttpCall] = []
    messages: list[MessageRef] = []
    signatures: list[SignatureRef] = []
    qualified_by_node: dict[Node, str] = {}
    for node in nodes:
        kind = TYPE_KINDS.get(node.type)
        name = field(node, "name")
        if kind is None or not name:
            continue
        parent = node.parent
        while parent is not None and parent not in qualified_by_node:
            parent = parent.parent
        scope = qualified_by_node[parent] if parent is not None else package
        qualified = f"{scope}.{name}" if scope else name
        qualified_by_node[node] = qualified
        class_anns = annotation_map(node)
        superclass_node = node.child_by_field_name("superclass")
        superclass = (
            text(superclass_node.named_children[0])
            if superclass_node and superclass_node.named_children
            else None
        )
        interface_nodes = node.child_by_field_name("interfaces")
        if interface_nodes is None:
            interface_nodes = next(iter(children(node, {"extends_interfaces"})), None)
        interfaces = tuple(
            text(n) for item in children(interface_nodes, {"type_list"}) for n in item.named_children
        )
        marks = modifiers(node)
        types.append(
            TypeDecl(
                name=name,
                qualified_name=qualified,
                kind=kind,
                span=span(node),
                is_abstract=kind is TypeKind.INTERFACE or "abstract" in marks,
                superclass=superclass,
                interfaces=interfaces,
                annotations=tuple(class_anns),
                is_public="public" in marks,
            )
        )
        own_fields = declarations(node, qualified)
        fields.extend(own_fields)
        field_types = {f.name: f.type_name or "" for f in own_fields}
        methods = children(node.child_by_field_name("body"), METHODS)
        method_names = {field(method, "name") for method in methods}
        for method in methods:
            declared = function(method, qualified, set(field_types), method_names)
            if declared is None:
                continue
            functions.append(declared)
            anns = annotation_map(method)
            looks_like_server = bool(
                class_anns.keys() & {"RestController", "Controller", "Path", "RequestMapping"}
            )
            routes = tuple(method_routes(anns, constants))
            for verb, route, framework, annotation in routes:
                for prefix in route_prefix(class_anns, constants):
                    raw = prefix.rstrip("/") + "/" + route.lstrip("/")
                    normalized = normalize_route(raw)
                    if "FeignClient" in class_anns:
                        clients.append(
                            HttpCall(
                                method=verb,
                                route=normalized,
                                raw=raw,
                                span=span(annotation),
                                client_lib="feign",
                            )
                        )
                    elif looks_like_server or framework == "jaxrs":
                        endpoints.append(
                            Endpoint(
                                method=verb,
                                route=normalized,
                                raw_route=raw,
                                handler=declared.name,
                                span=span(annotation),
                                framework=framework,
                            )
                        )
            if declared.is_public and not declared.is_constructor:
                signatures.append(
                    SignatureRef(
                        owner_type=qualified,
                        name=declared.name,
                        parameter_types=declared.parameter_types,
                        return_type=declared.return_type,
                        span=declared.span,
                        is_endpoint=bool(routes) and looks_like_server and "FeignClient" not in class_anns,
                    )
                )
            for annotation_name, ann_node in anns.items():
                if annotation_name in LISTENERS or annotation_name == "SendTo":
                    tech, key = LISTENERS.get(annotation_name, ("spring", "value"))
                    messages.extend(
                        MessageRef(
                            direction="produce" if annotation_name == "SendTo" else "consume",
                            topic=value,
                            raw=text(ann_node),
                            span=span(ann_node),
                            technology=tech,
                        )
                        for value in annotation_values(ann_node, constants, (key, "value"))
                    )
            body = method.child_by_field_name("body")
            if body is not None:
                for call in calls(body, constants, field_types):
                    if isinstance(call, HttpCall):
                        clients.append(call)
                    else:
                        messages.append(call)
    refs: dict[str, str] = {}
    for node in nodes:
        reference = ""
        if node.type == "type_identifier":
            reference = text(node)
        elif node.type in {"method_invocation", "method_reference", "field_access"}:
            receiver = field(node, "object")
            if receiver[:1].isupper():
                reference = receiver
        elif node.type in {"annotation", "marker_annotation"}:
            reference = field(node, "name")
        if reference:
            refs.setdefault(reference, str(node.start_point.row + 1))
    return SyntaxFile(
        path=path,
        blob=hashlib.sha256(source).hexdigest(),
        language="java",
        tier=Tier.PRECISE,
        plugin_id="java",
        plugin_version=version,
        package=package,
        capabilities=frozenset(Capability),
        types=tuple(types),
        functions=tuple(functions),
        fields=tuple(fields),
        imports=tuple(imports),
        type_refs=tuple(sorted(refs)),
        identifiers={
            IdentKind.CLASS: tuple(x.name for x in types),
            IdentKind.METHOD: tuple(x.name for x in functions),
            IdentKind.VARIABLE: tuple(
                sorted({field(n, "name") for n in nodes if n.type == "variable_declarator"} - {""})
            ),
        },
        comments=tuple(span(n) for n in nodes if n.type in COMMENTS),
        endpoints=tuple(endpoints),
        http_calls=tuple(clients),
        messages=tuple(messages),
        signatures=tuple(signatures),
        raw_facts={f"type_ref_line:{k}": (v,) for k, v in sorted(refs.items())},
        has_syntax_errors=root.has_error,
    )
