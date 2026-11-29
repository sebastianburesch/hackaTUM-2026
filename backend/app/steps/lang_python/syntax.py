"""Pure Python AST and tokenizer extraction with framework facts."""

import ast
import hashlib
import io
import tokenize
from collections.abc import Iterable, Iterator
from typing import Literal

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

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
VERBS: tuple[HttpMethod, ...] = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")


def code(node: ast.AST | None) -> str:
    return ast.unparse(node) if node is not None else ""


def span(node: ast.expr | ast.stmt) -> LineSpan:
    return LineSpan(
        start_line=node.lineno,
        end_line=node.end_lineno or node.lineno,
        start_col=node.col_offset,
        end_col=node.end_col_offset,
    )


def callable_name(node: ast.AST) -> str:
    value = node.func if isinstance(node, ast.Call) else node
    if isinstance(value, ast.Name):
        return value.id
    if isinstance(value, ast.Attribute):
        parent = callable_name(value.value)
        return f"{parent}.{value.attr}" if parent else value.attr
    return ""


def lit(node: ast.AST | None, constants: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value if isinstance(part, ast.Constant) and isinstance(part.value, str) else "${value}"
            for part in node.values
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = lit(node.left, constants), lit(node.right, constants)
        if right is not None:
            return (left if left is not None else "${BASE}") + right
    return None


def keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((tag.value for tag in call.keywords if tag.arg == name), None)


def body_nodes(body: Iterable[ast.AST]) -> Iterator[ast.AST]:
    queue = list(reversed(tuple(body)))
    while queue:
        item = queue.pop()
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        yield item
        queue.extend(reversed(list(ast.iter_child_nodes(item))))


def complexity(function: FunctionNode) -> tuple[int, int]:
    counter = CognitiveCounter()

    def visit(node: ast.AST, elif_branch: bool = False, boolean: type[ast.boolop] | None = None) -> None:
        if isinstance(node, ast.If):
            counter.hybrid() if elif_branch else counter.structural()
            visit(node.test)
            counter.enter()
            for statement in node.body:
                visit(statement)
            counter.leave()
            if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
                visit(node.orelse[0], True)
            elif node.orelse:
                counter.hybrid()
                counter.enter()
                for statement in node.orelse:
                    visit(statement)
                counter.leave()
            return
        structural = isinstance(
            node, (ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.ExceptHandler, ast.Match)
        )
        nested = structural or isinstance(node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef))
        logical = type(node.op) if isinstance(node, ast.BoolOp) else None
        if logical is not None and logical is not boolean:
            counter.logical_sequence((logical.__name__,))
        if isinstance(node, ast.Call) and callable_name(node) in {function.name, f"self.{function.name}"}:
            counter.recursion()
        if structural:
            counter.structural()
        if nested:
            counter.enter()
        for child in ast.iter_child_nodes(node):
            visit(child, boolean=logical)
        if nested:
            counter.leave()

    for node in function.body:
        visit(node)
    return counter.total, counter.max_nesting


def functions(node: FunctionNode, owner: str | None, names: set[str]) -> tuple[FunctionDecl, set[str]]:
    args = node.args
    annotations = [
        arg.annotation
        for arg in args.posonlyargs + args.args + args.kwonlyargs
        if arg.arg not in {"self", "cls"}
    ]
    annotations.extend(arg.annotation for arg in (args.vararg, args.kwarg) if arg is not None)
    parameters = tuple(code(annotation) or "unknown" for annotation in annotations)
    score, nesting = complexity(node)
    fields, intra, foreign = set(), set(), set()
    for part in body_nodes(node.body):
        if isinstance(part, ast.Attribute) and isinstance(part.value, ast.Name) and part.value.id == "self":
            if part.attr not in names:
                fields.add(part.attr)
        elif isinstance(part, ast.Call):
            called = callable_name(part)
            if called.startswith("self.") and called.removeprefix("self.") in names:
                intra.add(called.removeprefix("self."))
            elif "." in called:
                foreign.add(called)
    return FunctionDecl(
        name=node.name,
        owner_type=owner,
        signature=f"{node.name}({', '.join(parameters)})",
        parameter_types=parameters,
        return_type=code(node.returns) or None,
        span=span(node),
        cognitive=score,
        nesting_depth=nesting,
        field_accesses=tuple(sorted(fields)),
        annotations=tuple(callable_name(dec) for dec in node.decorator_list),
        intra_calls=tuple(sorted(intra)),
        foreign_calls=tuple(sorted(foreign)),
        is_constructor=node.name == "__init__",
        is_public=not node.name.startswith("_"),
        is_static=any(callable_name(dec) == "staticmethod" for dec in node.decorator_list),
    ), fields


def imports(tree: ast.Module) -> tuple[ImportRef, ...]:
    result: list[ImportRef] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            result.extend(
                ImportRef(raw=code(node), specifier=alias.name, span=span(node)) for alias in node.names
            )
        elif isinstance(node, ast.ImportFrom):
            spec = "." * node.level + (node.module or "")
            if spec:
                result.append(
                    ImportRef(
                        raw=code(node),
                        specifier=spec,
                        span=span(node),
                        names=tuple(alias.name for alias in node.names),
                    )
                )
    return tuple(
        sorted(result, key=lambda ref: (ref.span.start_line, ref.span.start_col or 0, ref.specifier))
    )


def server_routes(
    node: FunctionNode, constants: dict[str, str], routers: dict[str, tuple[str, str]]
) -> Iterator[Endpoint]:
    for annotation in node.decorator_list:
        if not isinstance(annotation, ast.Call):
            continue
        receiver, _, operation = callable_name(annotation).rpartition(".")
        operation = operation.upper()
        route = lit(annotation.args[0] if annotation.args else keyword(annotation, "path"), constants)
        if route is None or receiver not in routers:
            continue
        prefix, framework = routers[receiver]
        methods: tuple[HttpMethod, ...] = tuple(verb for verb in VERBS if verb == operation)
        if operation in {"ROUTE", "API_ROUTE"}:
            configured = keyword(annotation, "methods")
            valid = (
                {lit(part, constants) for part in configured.elts}
                if isinstance(configured, (ast.List, ast.Tuple))
                else {"GET"}
            )
            methods = tuple(verb for verb in VERBS if verb in valid)
        raw = prefix.rstrip("/") + "/" + route.lstrip("/")
        for method in methods:
            yield Endpoint(
                method=method,
                route=normalize_route(raw),
                raw_route=raw,
                handler=node.name,
                span=span(annotation),
                framework=framework,
            )


def comments(source: bytes) -> tuple[LineSpan, ...]:
    result = []
    try:
        for token in tokenize.tokenize(io.BytesIO(source).readline):
            if token.type == tokenize.COMMENT:
                line = token.line
                result.append(
                    LineSpan(
                        start_line=token.start[0],
                        end_line=token.end[0],
                        start_col=len(line[: token.start[1]].encode("utf-8")),
                        end_col=len(line[: token.end[1]].encode("utf-8")),
                    )
                )
    except (SyntaxError, UnicodeError, tokenize.TokenError, LookupError):
        pass
    return tuple(result)


def extract(path: str, source: bytes, version: str) -> SyntaxFile:
    result = {
        "path": path,
        "blob": hashlib.sha256(source).hexdigest(),
        "language": "python",
        "tier": Tier.PRECISE,
        "plugin_id": "python",
        "plugin_version": version,
    }
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return SyntaxFile.model_validate(result | {"has_syntax_errors": True})
    constants: dict[str, str] = {}
    routers = {}
    lib_names: dict[str, str] = {}
    route_types = {
        "FastAPI": "fastapi",
        "APIRouter": "fastapi",
        "Router": "starlette",
        "Starlette": "starlette",
        "Flask": "flask",
        "Blueprint": "flask",
    }
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                lib_names[alias.asname or alias.name] = alias.name
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else (node.target,)
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                literal = lit(node.value, constants)
                if literal is not None:
                    constants[target.id] = literal
                if isinstance(node.value, ast.Call):
                    constructor = callable_name(node.value).rsplit(".", 1)[-1]
                    if constructor in route_types:
                        routes = keyword(node.value, "prefix") or keyword(node.value, "url_prefix")
                        routers[target.id] = (lit(routes, constants) or "", route_types[constructor])
                    if constructor in {"Session", "Client", "AsyncClient"}:
                        lib_names[target.id] = callable_name(node.value).split(".", 1)[0]
    types: list[TypeDecl] = []
    methods: list[FunctionDecl] = []
    fields: list[FieldDecl] = []
    endpoints: list[Endpoint] = []
    signatures: list[SignatureRef] = []
    messages: list[MessageRef] = []

    def visit(body: list[ast.stmt], owner: str | None = None, names: set[str] | None = None) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                qualified = f"{owner}.{node.name}" if owner else node.name
                parents = tuple(code(parent) for parent in node.bases)
                types.append(
                    TypeDecl(
                        name=node.name,
                        qualified_name=qualified,
                        kind=TypeKind.CLASS,
                        span=span(node),
                        superclass=parents[0] if parents else None,
                        interfaces=parents[1:],
                        is_abstract=any(parent.endswith("ABC") for parent in parents),
                        annotations=tuple(callable_name(dec) for dec in node.decorator_list),
                        is_public=not node.name.startswith("_"),
                    )
                )
                visit(
                    node.body, qualified, {child.name for child in node.body if isinstance(child, FUNCTIONS)}
                )
            elif isinstance(node, FUNCTIONS):
                item, accesses = functions(node, owner, names or set())
                methods.append(item)
                routes = tuple(server_routes(node, constants, routers))
                endpoints.extend(routes)
                if item.is_public:
                    signatures.append(
                        SignatureRef(
                            owner_type=owner,
                            name=item.name,
                            parameter_types=item.parameter_types,
                            return_type=item.return_type,
                            span=item.span,
                            is_endpoint=bool(routes),
                        )
                    )
                if owner:
                    fields.extend(
                        FieldDecl(name=name, owner_type=owner, span=item.span)
                        for name in sorted(accesses)
                        if not any(field.name == name and field.owner_type == owner for field in fields)
                    )
                for dec in node.decorator_list:
                    full = callable_name(dec)
                    if full.endswith((".task", "shared_task")):
                        tag = lit(keyword(dec, "name"), constants) if isinstance(dec, ast.Call) else None
                        messages.append(
                            MessageRef(
                                direction="consume",
                                topic=tag or node.name,
                                raw=code(dec),
                                span=span(dec),
                                technology="celery",
                            )
                        )
            elif owner and isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                fields.append(
                    FieldDecl(
                        name=node.target.id,
                        owner_type=owner,
                        span=span(node),
                        type_name=code(node.annotation),
                    )
                )

    visit(tree.body)
    clients = []
    for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
        name = callable_name(call)
        receiver, _, operation = name.rpartition(".")
        base = lib_names.get(receiver, receiver.rsplit(".", 1)[-1])
        route = lit(call.args[0] if call.args else keyword(call, "url"), constants)
        if name == "path" and route is not None and len(call.args) > 1:
            endpoints.append(
                Endpoint(
                    method="ANY",
                    route=normalize_route(route),
                    raw_route=route,
                    handler=code(call.args[1]),
                    span=span(call),
                    framework="django",
                )
            )
        verb = next((key for key in VERBS if operation.upper() == key), None)
        if route is not None and verb and base in {"requests", "httpx", "session", "client"}:
            clients.append(
                HttpCall(
                    method=verb,
                    route=normalize_route(route),
                    raw=code(call),
                    span=span(call),
                    client_lib=base,
                )
            )
        if route is not None and operation in {"send_task", "produce", "publish", "subscribe", "send"}:
            tech = (
                "celery"
                if operation == "send_task"
                else "kafka"
                if any(hint in receiver.lower() for hint in ("kafka", "producer", "consumer"))
                else None
            )
            direction: Literal["consume", "produce"] = "consume" if operation == "subscribe" else "produce"
            if tech:
                messages.append(
                    MessageRef(
                        direction=direction, topic=route, raw=code(call), span=span(call), technology=tech
                    )
                )
    type_refs = {
        name.id
        for node in ast.walk(tree)
        if isinstance(node, (ast.AnnAssign, ast.arg)) and node.annotation
        for name in ast.walk(node.annotation)
        if isinstance(name, ast.Name)
    }
    type_refs.update(
        name.id
        for node in ast.walk(tree)
        if isinstance(node, FUNCTIONS) and node.returns
        for name in ast.walk(node.returns)
        if isinstance(name, ast.Name)
    )
    return SyntaxFile.model_validate(
        result
        | {
            "capabilities": frozenset(Capability),
            "imports": imports(tree),
            "types": tuple(types),
            "functions": tuple(methods),
            "fields": tuple(fields),
            "type_refs": tuple(sorted(type_refs)),
            "identifiers": {
                IdentKind.CLASS: tuple(t.name for t in types),
                IdentKind.METHOD: tuple(m.name for m in methods),
            },
            "comments": comments(source),
            "endpoints": tuple(endpoints),
            "http_calls": tuple(clients),
            "messages": tuple(messages),
            "signatures": tuple(signatures),
        }
    )
