"""Interface contracts between code parts: endpoints, HTTP calls, messaging, OpenAPI, infrastructure
(Abschnitt 11.4/11.5, BE-19). ``normalize_route`` is THE route normalization all language plugins use."""

import re
from typing import Literal

from pydantic import Field

from app.domain.models.common import CodeSpan, LineSpan, Model, NonEmptyStr
from app.domain.models.graph import Edge

UNKNOWN_BASE = "{*}"
"""Prefix marking a route whose base comes from a variable (``${BASE_URL}owners``). The matcher (BE-19)
falls back to suffix matching for such routes. Distinct from ``{}`` (a path parameter)."""

PARAM = "{}"

HttpMethod = Literal["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "ANY"]

_SCHEME_HOST = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://[^/?#]*")
_PARAM_SEGMENT = re.compile(
    r"""^(
        \{[^}]*\}            # {id}  {id:\d+}  {}
      | :[A-Za-z_][\w]*\??   # :id   :id?
      | <[^>]*>              # <int:id>  <id>
      | \[\.{0,3}[^\]]*\]    # [id]  [...slug]
    )$""",
    re.VERBOSE,
)


def _matching_brace(text: str, open_index: int) -> int:
    """Index of the ``}`` closing the ``{`` at ``open_index`` (nesting-aware); -1 if unbalanced."""
    depth = 0
    for i in range(open_index, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _replace_template_expressions(text: str) -> str:
    """``${expr}`` (any nesting) → placeholder char ``\x00`` so it survives segment splitting."""
    out: list[str] = []
    i = 0
    while i < len(text):
        if text.startswith("${", i):
            end = _matching_brace(text, i + 1)
            if end == -1:
                out.append("\x00")
                break
            out.append("\x00")
            i = end + 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def normalize_route(raw: str) -> str:
    """Normalize a server route or client URL (Abschnitt 11.4) [POC: ``normalize_path``].

    - static segments keep their case
    - path parameters in any syntax (``{id}``, ``:id``, ``<int:id>``, ``${expr}``, ``[id]``) → ``{}``
    - duplicate ``/`` removed, query string and fragment cut, trailing ``/`` removed, leading ``/`` ensured
    - scheme and host of absolute URLs are dropped
    - an unknown base from a variable (``${BASE_URL}owners``) becomes the prefix ``{*}``
    """
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"`":
        text = text[1:-1].strip()
    text = _SCHEME_HOST.sub("", text, count=1)
    text = _replace_template_expressions(text)

    unknown_base = False
    if text.startswith("\x00"):
        unknown_base = True
        text = text[1:]
    for stop in ("?", "#"):
        index = text.find(stop)
        if index != -1:
            text = text[:index]

    segments: list[str] = []
    for segment in text.split("/"):
        if not segment:
            continue
        if "\x00" in segment or _PARAM_SEGMENT.match(segment):
            segments.append(PARAM)
        else:
            segments.append(segment)
    route = "/" + "/".join(segments)
    return UNKNOWN_BASE + route if unknown_base else route


def has_unknown_base(route: str) -> bool:
    return route.startswith(UNKNOWN_BASE)


def route_segments(route: str) -> tuple[str, ...]:
    """Segments of a normalized route without the unknown-base marker."""
    body = route[len(UNKNOWN_BASE) :] if has_unknown_base(route) else route
    return tuple(s for s in body.split("/") if s)


# ---------------------------------------------------------------------------------------------------------
# Raw facts extracted by language plugins (inside ``SyntaxFile``; blob-pure, therefore ``LineSpan``)
# ---------------------------------------------------------------------------------------------------------


class Endpoint(Model):
    """Server side: an HTTP endpoint declared in code."""

    method: HttpMethod
    route: NonEmptyStr
    """Normalized with :func:`normalize_route`."""
    raw_route: str
    handler: str | None = None
    """Handler symbol (method/function name or qualified name)."""
    span: LineSpan
    framework: NonEmptyStr
    """E.g. ``spring``, ``jaxrs``, ``nest``, ``express``, ``fastapi``, ``flask``, ``django``, ``net/http``."""


class HttpCall(Model):
    """Client side: an outgoing HTTP call."""

    method: HttpMethod
    route: NonEmptyStr
    raw: str
    span: LineSpan
    client_lib: NonEmptyStr
    """E.g. ``angular_httpclient``, ``fetch``, ``axios``, ``resttemplate``, ``webclient``, ``feign``, ``requests``."""


class MessageRef(Model):
    direction: Literal["produce", "consume"]
    topic: NonEmptyStr
    """Normalized topic/queue name (parameters → ``{}``)."""
    raw: str
    span: LineSpan
    technology: NonEmptyStr
    """E.g. ``kafka``, ``jms``, ``rabbitmq``, ``stomp``, ``websocket``, ``socketio``, ``nats``, ``celery``."""


# ---------------------------------------------------------------------------------------------------------
# Artifacts: OpenAPI specs (contracts.specs), infrastructure (infra.services), contract index
# ---------------------------------------------------------------------------------------------------------


class SpecEndpoint(Model):
    method: HttpMethod
    route: NonEmptyStr
    operation_id: str | None = None
    spec_span: CodeSpan
    implemented_by: str | None = None
    """Path of the file implementing the operation (method named like ``operationId``); ``None`` = not
    attributed, the endpoint is then ignored by the matcher ("lieber kein Vertrag als ein falsch verorteter")."""


class SpecFile(Model):
    path: NonEmptyStr
    title: str | None = None
    version: str | None = None
    server_prefix: str = ""
    external_refs_skipped: int = Field(default=0, ge=0)
    """External ``$ref`` are never fetched (Abschnitt 18.4)."""


class SpecEndpoints(Model):
    files: tuple[SpecFile, ...]
    endpoints: tuple[SpecEndpoint, ...]


class InfraService(Model):
    name: NonEmptyStr
    kind: Literal["compose", "kubernetes", "helm", "other"]
    source: CodeSpan
    image: str | None = None
    ports: tuple[int, ...] = ()


class ConfigUrl(Model):
    """A URL/hostname found in configuration (env vars, application.yml, …)."""

    url: NonEmptyStr
    host: str | None = None
    key: str | None = None
    source: CodeSpan


class InfraIndex(Model):
    services: tuple[InfraService, ...]
    urls: tuple[ConfigUrl, ...]


class ContractEndpoint(Model):
    id: NonEmptyStr
    """``endpoint:<METHOD>:<route>``."""
    method: HttpMethod
    route: NonEmptyStr
    span: CodeSpan
    handler: str | None = None
    framework: NonEmptyStr
    origin: Literal["code", "openapi"] = "code"


class ContractCall(Model):
    id: NonEmptyStr
    """``sha256(path|line|method|route)[:12]``."""
    method: HttpMethod
    route: NonEmptyStr
    span: CodeSpan
    client_lib: NonEmptyStr


class ContractMatch(Model):
    call_id: NonEmptyStr
    endpoint_id: NonEmptyStr
    via: Literal["exact", "placeholder", "suffix"]
    confidence: float = Field(ge=0.0, le=1.0)


class TopicInfo(Model):
    id: NonEmptyStr
    """``topic:<normalized_name>``."""
    name: NonEmptyStr
    technology: NonEmptyStr
    producers: tuple[CodeSpan, ...] = ()
    consumers: tuple[CodeSpan, ...] = ()


class ContractIndex(Model):
    endpoints: tuple[ContractEndpoint, ...]
    calls: tuple[ContractCall, ...]
    matches: tuple[ContractMatch, ...]
    broken_calls: tuple[str, ...] = ()
    """Call IDs without a matching endpoint."""
    orphan_endpoints: tuple[str, ...] = ()
    """Endpoint IDs nobody calls."""
    topics: tuple[TopicInfo, ...] = ()
    edges: tuple[Edge, ...] = ()
    """Contract edges (``http``, ``messaging``) between files/sub-systems; NOT mixed into ``model.graph``."""
