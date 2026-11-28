"""``parse.openapi`` and ``parse.infra`` (BE-19, stage 2): OpenAPI/Swagger specs and infrastructure, read only.

- OpenAPI 3 / Swagger 2 files (``openapi*``, ``swagger*``, ``api-docs*`` as YAML or JSON) are composed with the
  safe YAML loader; external ``$ref`` are counted, never fetched. Each operation is attributed to the file that
  implements it (a function named like the ``operationId``); without a unique hit ``implemented_by`` stays
  ``None`` ("lieber kein Vertrag als ein falsch verorteter") [POC: ``openapi.py``].
- Infrastructure: services from ``docker-compose*.yml``/``compose*.yml``, Kubernetes manifests and Helm charts;
  URLs/hostnames from configuration files (credentials and query strings are stripped before storing).
"""

import re
from collections import defaultdict
from typing import ClassVar, Literal

import yaml
from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.common import LineSpan
from app.domain.models.contracts import (
    ConfigUrl,
    HttpMethod,
    InfraIndex,
    InfraService,
    SpecEndpoint,
    SpecEndpoints,
    SpecFile,
    normalize_route,
)
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.contracts_flow._common import (
    basename,
    child,
    compose_all,
    eligible,
    first_line,
    last_line,
    mapping_items,
    read_text,
    scalar,
    walk_scalars,
)

SPEC_FILE = re.compile(r"^(openapi|swagger|api-docs)[^/]*\.(ya?ml|json)$", re.IGNORECASE)
HTTP_METHODS: dict[str, HttpMethod] = {
    "get": "GET",
    "put": "PUT",
    "post": "POST",
    "delete": "DELETE",
    "patch": "PATCH",
    "head": "HEAD",
    "options": "OPTIONS",
}
_SCHEME_HOST = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://[^/]*")


def server_prefix(root: yaml.Node) -> str:
    """Path prefix from ``servers[0].url`` (OpenAPI 3) or ``basePath`` (Swagger 2); ``""`` for ``/``."""
    raw: str | None = None
    servers = child(root, "servers")
    if isinstance(servers, yaml.SequenceNode) and servers.value:
        raw = scalar(child(servers.value[0], "url"))
    raw = raw if raw is not None else scalar(child(root, "basePath"))
    if not raw:
        return ""
    path = _SCHEME_HOST.sub("", raw.strip())
    route = normalize_route(path) if path else "/"
    return "" if route == "/" else route


def implementers(syntax: SyntaxIndex | None) -> dict[str, list[str]]:
    """Function name → paths of production source files declaring it."""
    result: dict[str, set[str]] = defaultdict(set)
    for file in syntax.files if syntax else ():
        if file.is_test or file.is_generated:
            continue
        for function in file.functions:
            result[function.name].add(file.path)
    return {name: sorted(paths) for name, paths in result.items()}


def attribute(operation_id: str | None, index: dict[str, list[str]], with_endpoints: set[str]) -> str | None:
    """Unique implementing file; with several candidates only a unique one that declares endpoints wins."""
    if not operation_id:
        return None
    candidates = index.get(operation_id, [])
    if len(candidates) == 1:
        return candidates[0]
    preferred = [p for p in candidates if p in with_endpoints]
    return preferred[0] if len(preferred) == 1 else None


def parse_spec(
    ctx: StepContext,
    path: str,
    text: str,
    index: dict[str, list[str]],
    with_endpoints: set[str],
) -> tuple[SpecFile, list[SpecEndpoint]] | None:
    documents = compose_all(text)
    root = documents[0] if documents else None
    if root is None or (child(root, "openapi") is None and child(root, "swagger") is None):
        return None
    prefix = server_prefix(root)
    external = sum(
        1 for key, node in walk_scalars(root) if key == "$ref" and not str(node.value).startswith("#")
    )
    info = child(root, "info")
    endpoints: list[SpecEndpoint] = []
    for raw_path, _key_node, item in mapping_items(child(root, "paths")):
        for method_key, method_node, operation in mapping_items(item):
            method = HTTP_METHODS.get(method_key.lower())
            if method is None:
                continue
            operation_id = scalar(child(operation, "operationId"))
            span = LineSpan(start_line=first_line(method_node), end_line=last_line(operation))
            endpoints.append(
                SpecEndpoint(
                    method=method,
                    route=normalize_route(prefix + "/" + raw_path.lstrip("/")),
                    operation_id=operation_id,
                    spec_span=ctx.span(path, span),
                    implemented_by=attribute(operation_id, index, with_endpoints),
                )
            )
    spec = SpecFile(
        path=path,
        title=scalar(child(info, "title")),
        version=scalar(child(info, "version")),
        server_prefix=prefix,
        external_refs_skipped=external,
    )
    return spec, endpoints


class OpenApiParams(StepParams):
    max_spec_files: int = Field(default=50, ge=1)


@register_step
class ParseOpenApiStep(PipelineStep):
    id: ClassVar[str] = "parse.openapi"
    module_id: ClassVar[str] = "be-19"
    stage = Stage.PARSE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("inventory.files",)
    optional_requires: ClassVar[tuple[str, ...]] = ("syntax.files",)
    provides: ClassVar[tuple[str, ...]] = ("contracts.specs",)
    analysis_kinds: ClassVar[frozenset[str]] = frozenset({"repo"})
    Params: ClassVar[type[StepParams]] = OpenApiParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, OpenApiParams)
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        syntax = ctx.inputs.maybe("syntax.files", SyntaxIndex)
        index = implementers(syntax)
        with_endpoints = {f.path for f in syntax.files if f.endpoints} if syntax else set()
        candidates = [f for f in inventory.files if eligible(f) and SPEC_FILE.match(basename(f.path))]
        files: list[SpecFile] = []
        endpoints: list[SpecEndpoint] = []
        for item in candidates[: params.max_spec_files]:
            text = read_text(ctx, item)
            parsed = parse_spec(ctx, item.path, text, index, with_endpoints) if text else None
            if parsed is not None:
                files.append(parsed[0])
                endpoints.extend(parsed[1])
        endpoints.sort(key=lambda e: (e.spec_span.sort_key, e.method, e.route))
        return StepResult(
            artifacts={"contracts.specs": SpecEndpoints(files=tuple(files), endpoints=tuple(endpoints))}
        )


# ---------------------------------------------------------------------------------------------------------
# parse.infra
# ---------------------------------------------------------------------------------------------------------

COMPOSE_FILE = re.compile(r"^(docker-)?compose([.\-][^/]*)?\.ya?ml$", re.IGNORECASE)
CONFIG_SUFFIXES = (".yml", ".yaml", ".properties", ".conf", ".ini", ".toml", ".env")
K8S_KINDS = frozenset(
    {"Deployment", "StatefulSet", "DaemonSet", "Service", "Pod", "Job", "CronJob", "ReplicaSet", "Ingress"}
)
URL = re.compile(r"(?P<scheme>[A-Za-z][A-Za-z0-9+.\-]*)://(?P<rest>[^\s\"'<>`,;)\]}]+)")
IGNORED_HOST = re.compile(
    r"(^|\.)(w3\.org|apache\.org|json-schema\.org|schemastore\.org|github\.com|githubusercontent\.com"
    r"|gitlab\.com|xmlns\.com|example\.(com|org))$",
    re.IGNORECASE,
)
_KEY = re.compile(r"^\s*(?:-\s*)?[\"']?(?P<key>[A-Za-z_][\w.\-]*)[\"']?\s*[:=]")


def container_port(entry: yaml.Node) -> int | None:
    if isinstance(entry, yaml.MappingNode):
        value = scalar(child(entry, "target")) or scalar(child(entry, "containerPort"))
    else:
        value = scalar(entry)
    if value is None:
        return None
    last = value.split("/")[0].split(":")[-1]
    first = last.split("-")[0]
    return int(first) if first.isdigit() and 0 < int(first) < 65536 else None


def ports_of(node: yaml.Node | None) -> tuple[int, ...]:
    ports = {
        p
        for entry in (node.value if isinstance(node, yaml.SequenceNode) else ())
        if (p := container_port(entry))
    }
    return tuple(sorted(ports))


def compose_services(ctx: StepContext, path: str, text: str) -> list[InfraService]:
    services: list[InfraService] = []
    for root in compose_all(text)[:1]:
        for name, key_node, body in mapping_items(child(root, "services")):
            services.append(
                InfraService(
                    name=name,
                    kind="compose",
                    source=ctx.span(
                        path, LineSpan(start_line=first_line(key_node), end_line=last_line(body))
                    ),
                    image=scalar(child(body, "image")),
                    ports=ports_of(child(body, "ports")),
                )
            )
    return services


def _k8s_containers(spec: yaml.Node | None) -> list[yaml.Node]:
    """Containers of a pod spec, a workload template or a CronJob job template."""
    for path in (
        ("containers",),
        ("template", "spec", "containers"),
        ("jobTemplate", "spec", "template", "spec", "containers"),
    ):
        node = spec
        for part in path:
            node = child(node, part)
        if isinstance(node, yaml.SequenceNode):
            return list(node.value)
    return []


def kubernetes_services(ctx: StepContext, path: str, text: str) -> list[InfraService]:
    if "apiVersion" not in text or "kind" not in text:
        return []
    services: list[InfraService] = []
    for document in compose_all(text):
        kind = scalar(child(document, "kind"))
        name = scalar(child(child(document, "metadata"), "name"))
        if kind not in K8S_KINDS or not name:
            continue
        spec = child(document, "spec")
        containers = _k8s_containers(spec)
        image = next((img for c in containers if (img := scalar(child(c, "image")))), None)
        ports: set[int] = set(ports_of(child(spec, "ports")))
        for container in containers:
            ports.update(ports_of(child(container, "ports")))
        services.append(
            InfraService(
                name=name,
                kind="kubernetes",
                source=ctx.span(
                    path, LineSpan(start_line=first_line(document), end_line=last_line(document))
                ),
                image=image,
                ports=tuple(sorted(ports)),
            )
        )
    return services


def helm_chart(ctx: StepContext, path: str, text: str) -> list[InfraService]:
    for root in compose_all(text)[:1]:
        name_node = child(root, "name")
        name = scalar(name_node)
        if name and name_node is not None:
            line = LineSpan(start_line=first_line(name_node), end_line=first_line(name_node))
            return [InfraService(name=name, kind="helm", source=ctx.span(path, line))]
    return []


def is_config(item: InventoryFile) -> bool:
    name = basename(item.path).lower()
    if SPEC_FILE.match(name) or item.path.startswith((".github/", ".gitlab/")):
        return False
    return item.file_class is FileClass.CONFIG and (name.endswith(CONFIG_SUFFIXES) or name.startswith(".env"))


def clean_url(scheme: str, rest: str) -> tuple[str, str | None] | None:
    """``scheme://host[:port]/path`` without credentials, query and fragment; ``None`` for ignored hosts."""
    rest = re.split(r"[?#]", rest, maxsplit=1)[0]
    authority, _, path = rest.partition("/")
    authority = authority.rsplit("@", 1)[-1]
    host = authority.split(":")[0].strip("[]").lower() or None
    if host is None or "$" in host or "{" in host or IGNORED_HOST.search(host):
        return None
    url = f"{scheme.lower()}://{authority}" + (f"/{path}" if path else "")
    return url.rstrip("/") or url, host


def config_urls(ctx: StepContext, path: str, text: str) -> list[ConfigUrl]:
    urls: list[ConfigUrl] = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//", ";")):
            continue
        key_match = _KEY.match(line)
        for match in URL.finditer(line):
            cleaned = clean_url(match["scheme"], match["rest"])
            if cleaned is None:
                continue
            urls.append(
                ConfigUrl(
                    url=cleaned[0],
                    host=cleaned[1],
                    key=key_match["key"] if key_match else None,
                    source=ctx.span(path, LineSpan(start_line=number, end_line=number)),
                )
            )
    return urls


class InfraParams(StepParams):
    max_urls: int = Field(default=500, ge=0)


@register_step
class ParseInfraStep(PipelineStep):
    id: ClassVar[str] = "parse.infra"
    module_id: ClassVar[str] = "be-19"
    stage = Stage.PARSE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("inventory.files",)
    provides: ClassVar[tuple[str, ...]] = ("infra.services",)
    analysis_kinds: ClassVar[frozenset[str]] = frozenset({"repo"})
    Params: ClassVar[type[StepParams]] = InfraParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, InfraParams)
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        services: list[InfraService] = []
        urls: list[ConfigUrl] = []
        for item in inventory.files:
            if not eligible(item) or not is_config(item):
                continue
            text = read_text(ctx, item)
            if not text:
                continue
            name = basename(item.path)
            kind: Literal["compose", "chart", "yaml", "other"] = (
                "compose"
                if COMPOSE_FILE.match(name)
                else "chart"
                if name == "Chart.yaml"
                else "yaml"
                if name.lower().endswith((".yml", ".yaml"))
                else "other"
            )
            if kind == "compose":
                services.extend(compose_services(ctx, item.path, text))
            elif kind == "chart":
                services.extend(helm_chart(ctx, item.path, text))
            elif kind == "yaml" and "{{" not in text:
                services.extend(kubernetes_services(ctx, item.path, text))
            urls.extend(config_urls(ctx, item.path, text))
        services.sort(key=lambda s: (s.source.sort_key, s.name))
        unique_urls = {(u.source.sort_key, u.url): u for u in urls}
        ordered = [unique_urls[k] for k in sorted(unique_urls)][: params.max_urls]
        return StepResult(
            artifacts={"infra.services": InfraIndex(services=tuple(services), urls=tuple(ordered))}
        )
