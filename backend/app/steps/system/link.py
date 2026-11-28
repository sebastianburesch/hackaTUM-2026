"""``system.link`` (BE-27, stage 3, system analyses only): connections between repositories [POC: ``stages/link.py``].

| kind | detection |
|---|---|
| ``http`` | ``contracts.index`` matches whose call and endpoint live in different repos; cross-repo broken calls (target =
  repo whose endpoints share the longest route prefix, only if it has endpoints) with status ``broken`` |
| ``library`` | a manifest declares a package another repo publishes (Maven ``group:artifact``, npm, Go, PyPI name);
  ``version_drift`` when consumers declare different versions or differ from the published version |
| ``messaging`` | topic producer in repo A ↔ consumer in repo B |
| ``proto`` | ``.proto`` files with the same name in several repos; identical blob ``ok``, else ``divergent`` |
| ``infra`` | URL host in configuration ↔ Compose/K8s service; owner = repo named like the service whose block holds
  the URL (else the repo of the file), target = repo named like the URL's service |
| ``co_change`` | commits in both repos within ±48 h touching both ends of an HTTP contract, ≥ 3 times |

Repos come from ``ctx.analysis.system_parts`` (sorted by key); at most 300 items per connection, sorted.
"""

import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.contracts import route_segments
from app.domain.ids import repo_id
from app.domain.models.common import CodeSpan, LineSpan
from app.domain.models.contracts import (
    PARAM,
    ContractCall,
    ContractEndpoint,
    ContractIndex,
    InfraIndex,
    InfraService,
)
from app.domain.models.dependencies import Manifest, ManifestIndex
from app.domain.models.history import CommitLog
from app.domain.models.inventory import FileInventory
from app.domain.models.parse import LocTable
from app.domain.models.system import (
    MAX_ITEMS_PER_CONNECTION,
    ConnectionItem,
    ConnectionKind,
    SystemConnection,
    SystemGraph,
    SystemRepo,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult

Pair = tuple[str, str]


def repo_of(path: str) -> str:
    return path.split("/", 1)[0]


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _common_prefix(a: tuple[str, ...], b: tuple[str, ...]) -> int:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y and PARAM not in (x, y):
            break
        n += 1
    return n


def target_repo(call: ContractCall, endpoints: tuple[ContractEndpoint, ...]) -> str | None:
    """Repository whose endpoints share the longest route prefix with ``call`` (own repo wins ties)."""
    segments = route_segments(call.route)
    best: dict[str, int] = {}
    for endpoint in endpoints:
        best[endpoint.span.repo] = max(
            best.get(endpoint.span.repo, 0), _common_prefix(segments, route_segments(endpoint.route))
        )
    if not best:
        return None
    return min(best, key=lambda repo: (-best[repo], repo != call.span.repo, repo))


def label_of(call: ContractCall) -> str:
    return f"{call.method} {call.route}"


class Connections:
    def __init__(self) -> None:
        self.items: dict[tuple[ConnectionKind, str, str], list[ConnectionItem]] = defaultdict(list)

    def add(self, kind: ConnectionKind, source: str, target: str, item: ConnectionItem) -> None:
        if source != target:
            self.items[(kind, source, target)].append(item)

    def build(self) -> tuple[SystemConnection, ...]:
        result: list[SystemConnection] = []
        for kind, source, target in sorted(self.items, key=lambda k: (k[1], k[2], k[0].value)):
            unique = {
                (
                    i.label,
                    i.status,
                    i.source.sort_key if i.source else (),
                    i.target.sort_key if i.target else (),
                ): i
                for i in self.items[(kind, source, target)]
            }
            ordered = [unique[k] for k in sorted(unique)]
            result.append(
                SystemConnection(
                    kind=kind,
                    source_repo=source,
                    target_repo=target,
                    count=len(ordered),
                    items=tuple(ordered[:MAX_ITEMS_PER_CONNECTION]),
                )
            )
        return tuple(result)


def link_http(index: ContractIndex, out: Connections) -> None:
    calls = {c.id: c for c in index.calls}
    endpoints = {e.id: e for e in index.endpoints}
    for match in index.matches:
        call, endpoint = calls.get(match.call_id), endpoints.get(match.endpoint_id)
        if call and endpoint:
            out.add(
                ConnectionKind.HTTP,
                call.span.repo,
                endpoint.span.repo,
                ConnectionItem(label=label_of(call), source=call.span, target=endpoint.span),
            )
    for cid in index.broken_calls:
        call = calls.get(cid)
        target = target_repo(call, index.endpoints) if call else None
        if call and target and target != call.span.repo:
            out.add(
                ConnectionKind.HTTP,
                call.span.repo,
                target,
                ConnectionItem(label=label_of(call), source=call.span, status="broken"),
            )


def published_version(manifest: Manifest) -> str | None:
    """Local adapter for CCR-0127 (``Manifest.published_version``, filled by BE-08)."""
    value = getattr(manifest, "published_version", None)
    return value if isinstance(value, str) and value else None


def _bare(version: str | None) -> str | None:
    return re.sub(r"^[\^~=v<>\s]+", "", version).strip() if version else None


def link_libraries(ctx: StepContext, manifests: ManifestIndex, out: Connections) -> None:
    publishers: dict[str, list[Manifest]] = defaultdict(list)
    for manifest in manifests.manifests:
        if manifest.published_name:
            publishers[manifest.published_name].append(manifest)
    uses: dict[str, list[tuple[Manifest, int, str | None]]] = defaultdict(list)
    for manifest in manifests.manifests:
        for dep in manifest.declared:
            if dep.name in publishers:
                uses[dep.name].append((manifest, dep.line, dep.version_spec))
    for name in sorted(uses):
        for publisher in publishers[name]:
            owner = repo_of(publisher.path)
            consumers = [u for u in uses[name] if repo_of(u[0].path) != owner]
            published = _bare(published_version(publisher))
            versions = {_bare(v) for _m, _l, v in consumers if v} | ({published} if published else set())
            drift = len(versions) > 1
            for manifest, line, _version in consumers:
                status = "version_drift" if drift else "ok"
                out.add(
                    ConnectionKind.LIBRARY,
                    repo_of(manifest.path),
                    owner,
                    ConnectionItem(
                        label=name,
                        source=ctx.span(manifest.path, LineSpan(start_line=line, end_line=line)),
                        target=ctx.span(publisher.path, LineSpan(start_line=1, end_line=1)),
                        status=status,
                    ),
                )


def link_messaging(index: ContractIndex, out: Connections) -> None:
    for topic in index.topics:
        for producer in topic.producers:
            for consumer in topic.consumers:
                out.add(
                    ConnectionKind.MESSAGING,
                    producer.repo,
                    consumer.repo,
                    ConnectionItem(label=topic.name, source=producer, target=consumer),
                )


def link_protos(ctx: StepContext, inventory: FileInventory, out: Connections) -> None:
    by_name: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for f in inventory.files:
        if f.path.endswith(".proto"):
            by_name[f.path.rsplit("/", 1)[-1]].append((f.path, f.blob))
    first = LineSpan(start_line=1, end_line=1)
    for name in sorted(by_name):
        copies = sorted(by_name[name])
        for i, (path_a, blob_a) in enumerate(copies):
            for path_b, blob_b in copies[i + 1 :]:
                if repo_of(path_a) == repo_of(path_b):
                    continue
                out.add(
                    ConnectionKind.PROTO,
                    repo_of(path_a),
                    repo_of(path_b),
                    ConnectionItem(
                        label=name,
                        source=ctx.span(path_a, first),
                        target=ctx.span(path_b, first),
                        status="ok" if blob_a == blob_b else "divergent",
                    ),
                )


def repo_named(name: str, image: str | None, repos: list[str]) -> str | None:
    wanted = {_norm(name)} | ({_norm(image.split(":")[0].rsplit("/", 1)[-1])} if image else set())
    exact = [r for r in repos if _norm(r) in wanted]
    return exact[0] if exact else None


def link_infra(infra: InfraIndex, repos: list[str], out: Connections) -> None:
    services: dict[str, InfraService] = {}
    for service in sorted(infra.services, key=lambda s: s.source.sort_key):
        services.setdefault(service.name.lower(), service)
    for url in infra.urls:
        target_service = services.get((url.host or "").lower())
        if target_service is None:
            continue
        target = repo_named(target_service.name, target_service.image, repos) or target_service.source.repo
        # the service block holding the URL (Compose env); fallback: nearest preceding service in the file
        preceding = [
            s
            for s in infra.services
            if s.source.path == url.source.path and s.source.start_line <= url.source.start_line
        ]
        owner = url.source.repo
        if preceding:
            block = max(preceding, key=lambda s: (s.source.start_line, s.name))
            owner = repo_named(block.name, block.image, repos) or owner
        out.add(
            ConnectionKind.INFRA,
            owner,
            target,
            ConnectionItem(label=url.url, source=url.source, target=target_service.source),
        )


def link_co_changes(
    index: ContractIndex, log: CommitLog, window_hours: int, min_times: int, out: Connections
) -> None:
    calls = {c.id: c for c in index.calls}
    endpoints = {e.id: e for e in index.endpoints}
    pairs: dict[Pair, tuple[CodeSpan, CodeSpan]] = {}
    for match in index.matches:
        call, endpoint = calls.get(match.call_id), endpoints.get(match.endpoint_id)
        if call and endpoint and call.span.repo != endpoint.span.repo:
            pairs.setdefault((call.span.path, endpoint.span.path), (call.span, endpoint.span))
    if not pairs:
        return
    touches: dict[str, list[datetime]] = defaultdict(list)
    for commit in log.commits:
        if commit.is_merge or commit.is_mass_change or commit.is_bot:
            continue
        for change in commit.files:
            touches[change.path].append(commit.committer_date)
    window = timedelta(hours=window_hours)
    for (a, b), (span_a, span_b) in sorted(pairs.items()):
        times = sum(
            1 for da in touches.get(a, []) if any(abs(da - db) <= window for db in touches.get(b, []))
        )
        if times >= min_times:
            out.add(
                ConnectionKind.CO_CHANGE,
                span_a.repo,
                span_b.repo,
                ConnectionItem(
                    label=f"{a} ↔ {b} ({times}×)", source=span_a, target=span_b, status=f"co_changed:{times}"
                ),
            )


def repo_role(key: str, index: ContractIndex, manifests: ManifestIndex | None) -> str | None:
    has_endpoints = any(e.span.repo == key and e.origin == "code" for e in index.endpoints)
    has_calls = any(c.span.repo == key for c in index.calls)
    if has_endpoints:
        return "backend"
    if has_calls:
        return "frontend"
    if manifests and any(repo_of(m.path) == key and m.published_name for m in manifests.manifests):
        return "library"
    return None


class LinkParams(StepParams):
    co_change_window_hours: int = Field(default=48, ge=1)
    co_change_min_times: int = Field(default=3, ge=1)


@register_step
class SystemLinkStep(PipelineStep):
    id: ClassVar[str] = "system.link"
    module_id: ClassVar[str] = "be-27"
    stage = Stage.MODEL
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("contracts.index",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "deps.manifests",
        "infra.services",
        "history.commits",
        "inventory.files",
        "metrics.loc",
    )
    provides: ClassVar[tuple[str, ...]] = ("system.graph",)
    analysis_kinds: ClassVar[frozenset[str]] = frozenset({"system"})
    Params: ClassVar[type[StepParams]] = LinkParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, LinkParams)
        index = ctx.inputs.get("contracts.index", ContractIndex)
        manifests = ctx.inputs.maybe("deps.manifests", ManifestIndex)
        infra = ctx.inputs.maybe("infra.services", InfraIndex)
        log = ctx.inputs.maybe("history.commits", CommitLog)
        inventory = ctx.inputs.maybe("inventory.files", FileInventory)
        loc = ctx.inputs.maybe("metrics.loc", LocTable)
        repos = sorted({key for key, _aid, _sha in ctx.analysis.system_parts})
        if not repos and inventory is not None:
            repos = sorted({repo_of(f.path) for f in inventory.files if "/" in f.path})
        out = Connections()
        link_http(index, out)
        if manifests is not None:
            link_libraries(ctx, manifests, out)
        link_messaging(index, out)
        if inventory is not None:
            link_protos(ctx, inventory, out)
        if infra is not None:
            link_infra(infra, repos, out)
        if log is not None:
            link_co_changes(index, log, params.co_change_window_hours, params.co_change_min_times, out)
        lines: dict[str, int] = defaultdict(int)
        for entry in loc.files if loc else ():
            lines[repo_of(entry.path)] += entry.code
        graph = SystemGraph(
            repos=tuple(
                SystemRepo(
                    key=key,
                    entity_id=repo_id(key),
                    role=repo_role(key, index, manifests),
                    code_lines=lines[key],
                )
                for key in repos
            ),
            connections=tuple(c for c in out.build() if c.source_repo in repos and c.target_repo in repos),
        )
        return StepResult(artifacts={"system.graph": graph})
