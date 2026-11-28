"""``analyze.system`` and ``explain.view.system`` (BE-27).

Findings (system scope): SYS-001 broken contract across repos (the target repo has endpoints by construction of
``system.link``), CON-002 orphaned endpoints grouped per repo (shared rule, only when the system has client calls),
SYS-002 version drift of a shared library, SYS-003 cross-repo hidden coupling (top 20 by co-change count), SYS-004
divergent ``.proto`` copies, SYS-005 repo with endpoints that no other repo reaches (only when the system has
cross-repo connections at all). Metrics: items per repo pair, dependents/dependencies per repo, broken and
orphaned contracts of the system.

The view also covers monorepos: there the nodes are the sub-systems (``repo.profile.subsystems``) and the
connections come from ``contracts.index`` (HTTP and messaging between sub-system roots); no findings.
"""

import re
from collections import defaultdict
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.canonical import round_half_up
from app.domain.fingerprint import contract_anchor, grouped_anchor
from app.domain.ids import dependency_id, file_id, repo_id, subsystem_id
from app.domain.models.common import CodeSpan, SourceRef
from app.domain.models.contracts import ContractIndex
from app.domain.models.dependencies import ManifestIndex
from app.domain.models.facts import Fact
from app.domain.models.findings import FindingList
from app.domain.models.inventory import RepoProfile
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.system import (
    MAX_ITEMS_PER_CONNECTION,
    ConnectionItem,
    ConnectionKind,
    SystemConnection,
    SystemGraph,
    SystemRepo,
)
from app.domain.models.views import FindingCardData, SystemView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult

M_PAIR = "system.pair_coupling"
M_DEPENDENTS = "system.dependents"
M_DEPENDENCIES = "system.dependencies"
M_BROKEN = "system.broken_contracts"
M_ORPHANS = "system.orphan_endpoints"
M_CONNECTIONS = "system.connections"
ROOT = "repo:"
_LABEL = re.compile(r"^(?P<method>[A-Z]+) (?P<route>\S+)$")
_TIMES = re.compile(r"^co_changed:(\d+)$")


def _fact(
    step: PipelineStep, metric: str, entity: str, value: float | int, label: str, spans: list[CodeSpan]
) -> Fact:
    source = SourceRef(step_id=step.id, step_version=step.version, module_id=step.module_id)
    ordered = tuple(sorted(spans, key=lambda s: s.sort_key))[:20]
    return Fact.make(metric, entity, value, label, source, spans=ordered)


def _metrics(step_id: str, rows: list[tuple[str, str, float | None]]) -> MetricTable:
    unique = {(m, e): v for m, e, v in rows}
    return MetricTable(
        step_id=step_id,
        rows=tuple(
            MetricRow(metric_id=m, entity_id=e, value=None if v is None else round_half_up(v, 6))
            for (m, e), v in sorted(unique.items())
        ),
    )


def _items(graph: SystemGraph, kind: ConnectionKind) -> list[tuple[SystemConnection, ConnectionItem]]:
    return [(c, i) for c in graph.connections if c.kind is kind for i in c.items]


class SystemParams(StepParams):
    max_coupling_findings: int = Field(default=20, ge=0)
    max_broken_findings: int = Field(default=50, ge=0)


@register_step
class AnalyzeSystemStep(PipelineStep):
    id: ClassVar[str] = "analyze.system"
    module_id: ClassVar[str] = "be-27"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("system.graph",)
    optional_requires: ClassVar[tuple[str, ...]] = ("contracts.index", "deps.manifests", "history.commits")
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.system", "findings/analyze.system")
    analysis_kinds: ClassVar[frozenset[str]] = frozenset({"system"})
    Params: ClassVar[type[StepParams]] = SystemParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, SystemParams)
        graph = ctx.inputs.get("system.graph", SystemGraph)
        index = ctx.inputs.maybe("contracts.index", ContractIndex)
        manifests = ctx.inputs.maybe("deps.manifests", ManifestIndex)
        fb = ctx.findings.for_step(self)

        broken = [(c, i) for c, i in _items(graph, ConnectionKind.HTTP) if i.status == "broken" and i.source]
        for conn, item in broken[: params.max_broken_findings]:
            assert item.source is not None
            match = _LABEL.match(item.label)
            method, route = (match["method"], match["route"]) if match else ("ANY", item.label)
            fb.add(
                rule_id="SYS-001",
                entities=(file_id(item.source.path), repo_id(conn.source_repo), repo_id(conn.target_repo)),
                occurrences=(item.source,),
                facts=(
                    _fact(
                        self,
                        M_BROKEN,
                        repo_id(conn.source_repo),
                        sum(1 for c, _i in broken if c.source_repo == conn.source_repo),
                        f"{item.label} hat keinen Endpunkt in {conn.target_repo}",
                        [item.source],
                    ),
                ),
                template_vars={
                    "label": item.label,
                    "path": item.source.path,
                    "source_repo": conn.source_repo,
                    "target_repo": conn.target_repo,
                },
                anchor=contract_anchor(method, route, item.source.path),
            )

        orphan_count: dict[str, int] = defaultdict(int)
        if index is not None and index.calls:
            endpoints = {e.id: e for e in index.endpoints}
            per_repo: dict[str, list[str]] = defaultdict(list)
            for eid in index.orphan_endpoints:
                if eid in endpoints:
                    per_repo[endpoints[eid].span.repo].append(eid)
            for repo_key in sorted(per_repo):
                ids = per_repo[repo_key]
                orphan_count[repo_key] = len(ids)
                spans = [endpoints[e].span for e in ids]
                fb.add(
                    rule_id="CON-002",
                    entities=(repo_id(repo_key), *ids),
                    occurrences=spans,
                    facts=(
                        _fact(
                            self,
                            M_ORPHANS,
                            repo_id(repo_key),
                            len(ids),
                            f"{len(ids)} Endpunkt(e) ohne Aufrufer in {repo_key}",
                            spans,
                        ),
                    ),
                    template_vars={
                        "path": repo_key,
                        "n": len(ids),
                        "routes": [f"{endpoints[e].method} {endpoints[e].route}" for e in ids],
                    },
                    anchor=grouped_anchor("CON-002", repo_id(repo_key)),
                )

        ecosystems = (
            {m.published_name: m.ecosystem for m in manifests.manifests if m.published_name}
            if manifests
            else {}
        )
        drift: dict[str, list[tuple[SystemConnection, ConnectionItem]]] = defaultdict(list)
        for conn, item in _items(graph, ConnectionKind.LIBRARY):
            if item.status == "version_drift":
                drift[item.label].append((conn, item))
        for name in sorted(drift):
            repos = sorted({r for c, _i in drift[name] for r in (c.source_repo, c.target_repo)})
            spans = sorted(
                {
                    s.sort_key: s for _c, i in drift[name] for s in (i.source, i.target) if s is not None
                }.values(),
                key=lambda s: s.sort_key,
            )
            dep = dependency_id(ecosystems.get(name, "other"), name)
            fb.add(
                rule_id="SYS-002",
                entities=(dep, *(repo_id(r) for r in repos)),
                occurrences=spans,
                facts=(
                    _fact(
                        self,
                        M_DEPENDENTS,
                        dep,
                        len(repos) - 1,
                        f"{name} wird in {len(repos)} Repos mit abweichenden Versionen genutzt",
                        spans,
                    ),
                ),
                template_vars={"library": name, "repos": repos},
                anchor=grouped_anchor(f"SYS-002:{name}", ROOT),
            )

        coupled: list[tuple[int, SystemConnection, ConnectionItem]] = []
        for conn, item in _items(graph, ConnectionKind.CO_CHANGE):
            counted = _TIMES.match(item.status)
            if item.source and item.target:
                coupled.append((int(counted[1]) if counted else 0, conn, item))
        coupled.sort(key=lambda t: (-t[0], t[2].label))
        for times, conn, item in coupled[: params.max_coupling_findings]:
            assert item.source is not None
            assert item.target is not None
            a, b = item.source.path, item.target.path
            fb.add(
                rule_id="SYS-003",
                entities=(file_id(a), file_id(b), repo_id(conn.source_repo), repo_id(conn.target_repo)),
                occurrences=(item.source, item.target),
                facts=(
                    _fact(
                        self,
                        M_PAIR,
                        repo_id(f"{conn.source_repo}->{conn.target_repo}"),
                        times,
                        f"{a} und {b} wurden {times}-mal innerhalb von 48 h gemeinsam geändert",
                        [item.source, item.target],
                    ),
                ),
                template_vars={"a": a, "b": b, "times": times},
            )

        for conn, item in _items(graph, ConnectionKind.PROTO):
            if item.status != "divergent" or item.source is None or item.target is None:
                continue
            fb.add(
                rule_id="SYS-004",
                entities=(
                    file_id(item.source.path),
                    file_id(item.target.path),
                    repo_id(conn.source_repo),
                    repo_id(conn.target_repo),
                ),
                occurrences=(item.source, item.target),
                facts=(
                    _fact(
                        self,
                        M_PAIR,
                        repo_id(f"{conn.source_repo}->{conn.target_repo}"),
                        conn.count,
                        f"{item.label} liegt in {conn.source_repo} und {conn.target_repo} in unterschiedlichen Fassungen vor",
                        [item.source, item.target],
                    ),
                ),
                template_vars={
                    "name": item.label,
                    "source_repo": conn.source_repo,
                    "target_repo": conn.target_repo,
                },
            )

        reached = {c.target_repo for c in graph.connections if c.kind is not ConnectionKind.CO_CHANGE}
        cross = [
            c
            for c in graph.connections
            if c.kind in (ConnectionKind.HTTP, ConnectionKind.MESSAGING, ConnectionKind.INFRA)
        ]
        if index is not None and cross:
            for repo in graph.repos:
                own = sorted(
                    (e for e in index.endpoints if e.span.repo == repo.key and e.origin == "code"),
                    key=lambda e: e.span.sort_key,
                )
                if own and repo.key not in reached:
                    fb.add(
                        rule_id="SYS-005",
                        entities=(repo.entity_id,),
                        occurrences=tuple(e.span for e in own[:20]),
                        facts=(
                            _fact(
                                self,
                                M_DEPENDENTS,
                                repo.entity_id,
                                0,
                                f"{repo.key} bietet {len(own)} Endpunkt(e) an, aber kein anderes Repo ruft sie auf",
                                [e.span for e in own],
                            ),
                        ),
                        template_vars={"repo": repo.key, "n": len(own)},
                    )

        rows: list[tuple[str, str, float | None]] = []
        dependents: dict[str, set[str]] = defaultdict(set)
        dependencies: dict[str, set[str]] = defaultdict(set)
        pair: dict[tuple[str, str], int] = defaultdict(int)
        for c in graph.connections:
            pair[(c.source_repo, c.target_repo)] += c.count
            if c.kind is not ConnectionKind.CO_CHANGE:
                dependents[c.target_repo].add(c.source_repo)
                dependencies[c.source_repo].add(c.target_repo)
        rows += [(M_PAIR, repo_id(f"{a}->{b}"), n) for (a, b), n in pair.items()]
        for repo in graph.repos:
            rows.append((M_DEPENDENTS, repo.entity_id, len(dependents[repo.key])))
            rows.append((M_DEPENDENCIES, repo.entity_id, len(dependencies[repo.key])))
            if index is not None and index.calls:
                rows.append((M_ORPHANS, repo.entity_id, orphan_count[repo.key]))
        rows.append((M_BROKEN, ROOT, len(broken)))
        rows.append(
            (M_ORPHANS, ROOT, sum(orphan_count.values()) if index is not None and index.calls else None)
        )
        rows.append((M_CONNECTIONS, ROOT, sum(c.count for c in graph.connections)))
        return StepResult(findings=fb.build(), metrics=_metrics(self.id, rows))


def subsystem_graph(
    index: ContractIndex, profile: RepoProfile | None
) -> tuple[tuple[SystemRepo, ...], tuple[SystemConnection, ...]]:
    """Monorepo view: sub-systems as nodes, HTTP/messaging contracts between their roots as connections."""
    roots = (
        sorted(((s.root.strip("/"), s.name) for s in profile.subsystems), key=lambda r: (-len(r[0]), r[1]))
        if profile
        else []
    )

    def owner(path: str) -> str | None:
        return next((name for root, name in roots if path == root or path.startswith(root + "/")), None)

    items: dict[tuple[ConnectionKind, str, str], list[ConnectionItem]] = defaultdict(list)
    calls = {c.id: c for c in index.calls}
    endpoints = {e.id: e for e in index.endpoints}
    for match in index.matches:
        call, endpoint = calls.get(match.call_id), endpoints.get(match.endpoint_id)
        if call and endpoint:
            a, b = owner(call.span.path), owner(endpoint.span.path)
            if a and b and a != b:
                items[(ConnectionKind.HTTP, a, b)].append(
                    ConnectionItem(
                        label=f"{call.method} {call.route}", source=call.span, target=endpoint.span
                    )
                )
    for topic in index.topics:
        for producer in topic.producers:
            for consumer in topic.consumers:
                a, b = owner(producer.path), owner(consumer.path)
                if a and b and a != b:
                    items[(ConnectionKind.MESSAGING, a, b)].append(
                        ConnectionItem(label=topic.name, source=producer, target=consumer)
                    )
    repos = tuple(
        SystemRepo(key=name, entity_id=subsystem_id(name), is_subsystem=True)
        for name in sorted({n for _r, n in roots})
    )
    connections = tuple(
        SystemConnection(
            kind=kind,
            source_repo=a,
            target_repo=b,
            count=len(found),
            items=tuple(
                sorted(found, key=lambda i: (i.label, i.source.sort_key if i.source else ()))[
                    :MAX_ITEMS_PER_CONNECTION
                ]
            ),
        )
        for (kind, a, b), found in sorted(items.items(), key=lambda kv: (kv[0][1], kv[0][2], kv[0][0].value))
    )
    return repos, connections


@register_step
class SystemViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.system"
    module_id: ClassVar[str] = "be-27"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    optional_requires: ClassVar[tuple[str, ...]] = (
        "system.graph",
        "contracts.index",
        "repo.profile",
        "findings.ranked_input",
    )
    provides: ClassVar[tuple[str, ...]] = ("view.system",)
    Params: ClassVar[type[StepParams]] = StepParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        graph = ctx.inputs.maybe("system.graph", SystemGraph)
        ranked = ctx.inputs.maybe("findings.ranked_input", FindingList)
        if graph is not None:
            findings = sorted(
                (
                    f
                    for f in (ranked.findings if ranked else ())
                    if f.scope == "system" or f.rule_id.startswith("SYS-")
                ),
                key=lambda f: (-f.priority, f.fingerprint),
            )
            cards = tuple(
                FindingCardData(
                    fingerprint=f.fingerprint,
                    rule_id=f.rule_id,
                    title=f.title,
                    summary=f.summary,
                    dimension=f.dimension,
                    severity=f.severity,
                    is_candidate=f.is_candidate,
                    impact=f.impact[0] if f.impact else None,
                    effort=f.effort,
                    primary_entity=f.entity_ids[0] if f.entity_ids else None,
                    primary_span=f.primary_span,
                )
                for f in findings
            )
            view = SystemView(repos=graph.repos, connections=graph.connections, findings=cards)
        else:
            index = ctx.inputs.maybe("contracts.index", ContractIndex)
            profile = ctx.inputs.maybe("repo.profile", RepoProfile)
            repos, connections = subsystem_graph(index, profile) if index else ((), ())
            view = SystemView(repos=repos, connections=connections, is_monorepo=True)
        return StepResult(artifacts={"view.system": view})
