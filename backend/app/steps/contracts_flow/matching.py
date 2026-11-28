"""``model.contracts`` (BE-19, stage 3): match client calls to endpoints, collect topics [POC: ``match_contracts``].

Matching rules (BE-19 profile):

- same number of segments, each segment equal or one side ``{}``; method equal or ``ANY`` on one side
- a call with unknown base (``{*}/owners``) is matched by suffix against the endpoint's last segments
- several candidates → exact before placeholder before suffix, then fewest placeholders, then path and line
- calls without any static segment cannot be judged: they are neither matched nor broken
- a call is only *broken* when the analysed scope declares endpoints at all (a pure frontend repo has no
  broken calls; the system analysis judges them against all repos)

OpenAPI operations become endpoints too (``origin="openapi"``): located at the implementing method when
``parse.openapi`` attributed them, otherwise at the operation in the spec file (generated server code is not in the
repository). Unattributed spec endpoints match with reduced confidence and are never reported as orphans
(module decision, see ``docs/contracts/CCR-0119-openapi-unattributed-endpoints.md``).
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import ClassVar, Literal

from app.contracts.stages import Scope, Stage
from app.domain.contracts import has_unknown_base, route_segments
from app.domain.ids import endpoint_id, file_id, sha256_hex, topic_id
from app.domain.models.common import CodeSpan, LineSpan
from app.domain.models.contracts import (
    PARAM,
    ContractCall,
    ContractEndpoint,
    ContractIndex,
    ContractMatch,
    SpecEndpoints,
    TopicInfo,
)
from app.domain.models.graph import MAX_EDGE_EVIDENCE, CodeGraph, Edge, EdgeKind
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.contracts_flow._common import sorted_spans

Via = Literal["exact", "placeholder", "suffix"]
VIA_RANK: dict[str, int] = {"exact": 0, "placeholder": 1, "suffix": 2}
VIA_CONFIDENCE: dict[str, float] = {"exact": 1.0, "placeholder": 0.9, "suffix": 0.7}
UNATTRIBUTED_SPEC_CONFIDENCE = 0.8
"""Cap for matches against spec operations without implementing file (heuristic:be-19)."""


@dataclass(frozen=True)
class EndpointCandidate:
    endpoint: ContractEndpoint
    unattributed: bool = False
    """OpenAPI operation located in the spec file (no implementing method found)."""


def call_id(path: str, line: int, method: str, route: str) -> str:
    """``sha256(path|line|method|route)[:12]`` (contract of ``ContractCall.id``)."""
    return sha256_hex(f"{path}|{line}|{method}|{route}")[:12]


def judgeable(route: str) -> bool:
    return any(segment != PARAM for segment in route_segments(route))


def _segments_match(a: Sequence[str], b: Sequence[str]) -> bool:
    return len(a) == len(b) and all(x == y or PARAM in (x, y) for x, y in zip(a, b, strict=True))


def _methods_match(call: str, endpoint: str) -> bool:
    return call == endpoint or "ANY" in (call, endpoint)


def classify(call: ContractCall, endpoint: ContractEndpoint) -> Via | None:
    """How ``call`` reaches ``endpoint`` (``None`` = not at all)."""
    if not _methods_match(call.method, endpoint.method):
        return None
    wanted = route_segments(call.route)
    offered = route_segments(endpoint.route)
    if has_unknown_base(call.route):
        if (
            wanted
            and len(offered) >= len(wanted)
            and _segments_match(wanted, offered[len(offered) - len(wanted) :])
        ):
            return "suffix"
        return None
    if not _segments_match(wanted, offered):
        return None
    return "exact" if tuple(wanted) == tuple(offered) else "placeholder"


def best_match(
    call: ContractCall, candidates: Iterable[EndpointCandidate]
) -> tuple[EndpointCandidate, Via] | None:
    found: list[tuple[tuple[int, int, int, str, str, int], EndpointCandidate, Via]] = []
    for candidate in candidates:
        via = classify(call, candidate.endpoint)
        if via is None:
            continue
        endpoint = candidate.endpoint
        key = (
            VIA_RANK[via],
            int(candidate.unattributed),
            route_segments(endpoint.route).count(PARAM),
            endpoint.span.repo,
            endpoint.span.path,
            endpoint.span.start_line,
        )
        found.append((key, candidate, via))
    if not found:
        return None
    _key, candidate, via = min(found, key=lambda item: item[0])
    return candidate, via


def collect_endpoints(
    ctx: StepContext, syntax: SyntaxIndex, specs: SpecEndpoints | None
) -> list[EndpointCandidate]:
    """Code endpoints plus OpenAPI operations; one endpoint per ID (code wins, then smallest location)."""
    by_id: dict[str, list[EndpointCandidate]] = defaultdict(list)
    for file in syntax.files:
        for e in file.endpoints:
            eid = endpoint_id(e.method, e.route)
            endpoint = ContractEndpoint(
                id=eid,
                method=e.method,
                route=e.route,
                span=ctx.span(file.path, e.span),
                handler=e.handler,
                framework=e.framework,
            )
            by_id[eid].append(EndpointCandidate(endpoint))
    functions = {(file.path, fn.name): fn.span for file in syntax.files for fn in file.functions}
    for spec in specs.endpoints if specs else ():
        eid = endpoint_id(spec.method, spec.route)
        if spec.implemented_by is not None:
            line = functions.get(
                (spec.implemented_by, spec.operation_id or ""), LineSpan(start_line=1, end_line=1)
            )
            span = ctx.span(spec.implemented_by, line)
        else:
            span = spec.spec_span
        endpoint = ContractEndpoint(
            id=eid,
            method=spec.method,
            route=spec.route,
            span=span,
            handler=spec.operation_id,
            framework="openapi",
            origin="openapi",
        )
        by_id[eid].append(EndpointCandidate(endpoint, unattributed=spec.implemented_by is None))
    chosen: list[EndpointCandidate] = []
    for eid in sorted(by_id):
        ordered = sorted(
            by_id[eid], key=lambda c: (c.endpoint.origin != "code", c.unattributed, c.endpoint.span.sort_key)
        )
        chosen.append(ordered[0])
    return chosen


def collect_calls(ctx: StepContext, syntax: SyntaxIndex) -> list[ContractCall]:
    calls: dict[str, ContractCall] = {}
    for file in syntax.files:
        for h in file.http_calls:
            cid = call_id(file.path, h.span.start_line, h.method, h.route)
            calls.setdefault(
                cid,
                ContractCall(
                    id=cid,
                    method=h.method,
                    route=h.route,
                    span=ctx.span(file.path, h.span),
                    client_lib=h.client_lib,
                ),
            )
    return sorted(calls.values(), key=lambda c: (c.span.sort_key, c.id))


def collect_topics(ctx: StepContext, syntax: SyntaxIndex) -> list[TopicInfo]:
    producers: dict[str, list[CodeSpan]] = defaultdict(list)
    consumers: dict[str, list[CodeSpan]] = defaultdict(list)
    technologies: dict[str, list[str]] = defaultdict(list)
    for file in syntax.files:
        for m in file.messages:
            (producers if m.direction == "produce" else consumers)[m.topic].append(
                ctx.span(file.path, m.span)
            )
            technologies[m.topic].append(m.technology)
    topics: list[TopicInfo] = []
    for name in sorted(technologies):
        techs = technologies[name]
        technology = min(set(techs), key=lambda t: (-techs.count(t), t))
        topics.append(
            TopicInfo(
                id=topic_id(name),
                name=name,
                technology=technology,
                producers=sorted_spans(producers[name]),
                consumers=sorted_spans(consumers[name]),
            )
        )
    return topics


def make_edges(
    kind: EdgeKind, pairs: Iterable[tuple[str, str, CodeSpan]], known: set[str] | None
) -> list[Edge]:
    grouped: dict[tuple[str, str], list[CodeSpan]] = defaultdict(list)
    for source_path, target_path, span in pairs:
        source, target = file_id(source_path), file_id(target_path)
        if source == target or (known is not None and (source not in known or target not in known)):
            continue
        grouped[(source, target)].append(span)
    return [
        Edge.make(kind, s, t, float(len(spans)), evidence=sorted_spans(spans)[:MAX_EDGE_EVIDENCE])
        for (s, t), spans in grouped.items()
    ]


def build_index(
    ctx: StepContext, syntax: SyntaxIndex, specs: SpecEndpoints | None, graph: CodeGraph | None
) -> ContractIndex:
    candidates = collect_endpoints(ctx, syntax, specs)
    calls = collect_calls(ctx, syntax)
    topics = collect_topics(ctx, syntax)
    matches: list[ContractMatch] = []
    broken: list[str] = []
    http_pairs: list[tuple[str, str, CodeSpan]] = []
    used: set[str] = set()
    for call in calls:
        if not judgeable(call.route):
            continue
        found = best_match(call, candidates)
        if found is None:
            if candidates:
                broken.append(call.id)
            continue
        candidate, via = found
        confidence = VIA_CONFIDENCE[via]
        if candidate.unattributed:
            confidence = min(confidence, UNATTRIBUTED_SPEC_CONFIDENCE)
        matches.append(
            ContractMatch(call_id=call.id, endpoint_id=candidate.endpoint.id, via=via, confidence=confidence)
        )
        used.add(candidate.endpoint.id)
        http_pairs.append((call.span.path, candidate.endpoint.span.path, call.span))
    orphans = sorted(c.endpoint.id for c in candidates if c.endpoint.id not in used and not c.unattributed)
    messaging_pairs = [
        (producer.path, consumer.path, producer)
        for topic in topics
        for producer in topic.producers
        for consumer in topic.consumers
    ]
    known = {e.id for e in graph.entities if e.id.startswith("file:")} if graph is not None else None
    edges = make_edges(EdgeKind.HTTP, http_pairs, known) + make_edges(
        EdgeKind.MESSAGING, messaging_pairs, known
    )
    return ContractIndex(
        endpoints=tuple(c.endpoint for c in candidates),
        calls=tuple(calls),
        matches=tuple(sorted(matches, key=lambda m: (m.call_id, m.endpoint_id))),
        broken_calls=tuple(sorted(set(broken))),
        orphan_endpoints=tuple(orphans),
        topics=tuple(topics),
        edges=tuple(sorted(edges, key=lambda e: e.id)),
    )


@register_step
class ModelContractsStep(PipelineStep):
    id: ClassVar[str] = "model.contracts"
    module_id: ClassVar[str] = "be-19"
    stage = Stage.MODEL
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("syntax.files", "model.graph")
    optional_requires: ClassVar[tuple[str, ...]] = (
        "contracts.specs",
        "model.architecture",
        "inventory.files",
        "model.modules",
    )
    provides: ClassVar[tuple[str, ...]] = ("contracts.index",)
    Params: ClassVar[type[StepParams]] = StepParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        syntax = ctx.inputs.get("syntax.files", SyntaxIndex)
        graph = ctx.inputs.get("model.graph", CodeGraph)
        specs = ctx.inputs.maybe("contracts.specs", SpecEndpoints)
        return StepResult(artifacts={"contracts.index": build_index(ctx, syntax, specs, graph)})
