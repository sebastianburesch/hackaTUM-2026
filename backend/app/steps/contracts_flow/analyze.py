"""``analyze.contracts`` (BE-19, D2): broken calls (CON-001), orphaned endpoints (CON-002), lonely topics (CON-003).

- CON-001 only when the scope declares endpoints at all; in a system analysis only for calls whose most likely
  target is the caller's own repository (cross-repo breaks are SYS-001 of BE-27).
- CON-002 grouped per file, only when the scope contains client calls at all (a pure API repo has no known
  clients, every endpoint would be "orphaned"); in a system analysis BE-27 reports them per repository.
- CON-003 only when both sides (producers and consumers) were recognised somewhere; otherwise topics are mostly
  dynamic and a "missing" side would be a false alarm [POC].
"""

from collections import Counter, defaultdict
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.fingerprint import contract_anchor, grouped_anchor
from app.domain.ids import file_id
from app.domain.models.contracts import PARAM, ContractCall, ContractEndpoint, ContractIndex, route_segments
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.contracts_flow._common import REPO, fact, metric_table

M_ENDPOINTS = "contracts.endpoints"
M_CALLS = "contracts.calls"
M_MATCH_RATE = "contracts.match_rate"
M_BROKEN = "contracts.broken_calls"
M_ORPHANS = "contracts.orphan_endpoints"
M_LONELY = "contracts.unmatched_topics"


def _common_prefix(a: tuple[str, ...], b: tuple[str, ...]) -> int:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y and PARAM not in (x, y):
            break
        n += 1
    return n


def likely_target_repo(call: ContractCall, endpoints: tuple[ContractEndpoint, ...]) -> str | None:
    """Repository whose endpoints share the longest route prefix with ``call`` (own repo wins ties)."""
    segments = route_segments(call.route)
    best: dict[str, int] = {}
    for endpoint in endpoints:
        score = _common_prefix(segments, route_segments(endpoint.route))
        best[endpoint.span.repo] = max(best.get(endpoint.span.repo, 0), score)
    if not best:
        return None
    return min(best, key=lambda repo: (-best[repo], repo != call.span.repo, repo))


class ContractsParams(StepParams):
    max_broken_findings: int = Field(default=20, ge=0)


@register_step
class AnalyzeContractsStep(PipelineStep):
    id: ClassVar[str] = "analyze.contracts"
    module_id: ClassVar[str] = "be-19"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "2"
    requires: ClassVar[tuple[str, ...]] = ("contracts.index",)
    optional_requires: ClassVar[tuple[str, ...]] = ("model.modules",)
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.contracts", "findings/analyze.contracts")
    Params: ClassVar[type[StepParams]] = ContractsParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ContractsParams)
        index = ctx.inputs.get("contracts.index", ContractIndex)
        system = ctx.analysis.kind == "system"
        fb = ctx.findings.for_step(self)
        calls = {c.id: c for c in index.calls}

        broken = [calls[cid] for cid in index.broken_calls if cid in calls]
        if system:
            broken = [c for c in broken if likely_target_repo(c, index.endpoints) == c.span.repo]
        per_file = Counter(c.span.path for c in broken)
        if index.endpoints:
            # One finding per (method, route, calling file) – the fingerprint anchor. A file that calls the same missing
            # endpoint several times (e.g. from several methods of a client service) is ONE finding with every call
            # site as an occurrence, never several findings with the same fingerprint.
            by_anchor: dict[str, list[ContractCall]] = defaultdict(list)
            for call in sorted(broken, key=lambda c: (c.span.sort_key, c.id)):
                by_anchor[contract_anchor(call.method, call.route, call.span.path)].append(call)
            for anchor, sites in list(by_anchor.items())[: params.max_broken_findings]:
                call = sites[0]
                path = call.span.path
                fb.add(
                    rule_id="CON-001",
                    entities=(file_id(path),),
                    occurrences=tuple(c.span for c in sites),
                    facts=(
                        fact(
                            self,
                            M_BROKEN,
                            file_id(path),
                            per_file[path],
                            f"{per_file[path]} call(s) without a matching endpoint in {path}",
                            [c.span for c in broken if c.span.path == path],
                        ),
                    ),
                    template_vars={"method": call.method, "route": call.route, "path": path},
                    anchor=anchor,
                )

        orphans_by_file: dict[str, list[ContractEndpoint]] = defaultdict(list)
        endpoints = {e.id: e for e in index.endpoints}
        for eid in index.orphan_endpoints:
            if eid in endpoints:
                orphans_by_file[endpoints[eid].span.path].append(endpoints[eid])
        if index.calls and not system:
            for path in sorted(orphans_by_file):
                group = orphans_by_file[path]
                spans = [e.span for e in group]
                fb.add(
                    rule_id="CON-002",
                    entities=(file_id(path), *(e.id for e in group)),
                    occurrences=spans,
                    facts=(
                        fact(
                            self,
                            M_ORPHANS,
                            file_id(path),
                            len(group),
                            f"{len(group)} endpoint(s) without a caller",
                            spans,
                        ),
                    ),
                    template_vars={
                        "path": path,
                        "n": len(group),
                        "routes": [f"{e.method} {e.route}" for e in group],
                    },
                    anchor=grouped_anchor("CON-002", file_id(path)),
                )

        has_producers = any(t.producers for t in index.topics)
        has_consumers = any(t.consumers for t in index.topics)
        lonely = [t for t in index.topics if bool(t.producers) != bool(t.consumers)]
        if has_producers and has_consumers:
            for topic in lonely:
                missing = "Consumer" if topic.producers else "Producer"
                spans = list(topic.producers or topic.consumers)
                fb.add(
                    rule_id="CON-003",
                    entities=(topic.id,),
                    occurrences=spans,
                    facts=(
                        fact(
                            self,
                            M_LONELY,
                            topic.id,
                            1,
                            f"Topic {topic.name} ({topic.technology}) hat keinen {missing}",
                            spans,
                        ),
                    ),
                    template_vars={"topic": topic.name, "technology": topic.technology, "missing": missing},
                )

        judged = len(index.matches) + len(index.broken_calls)
        rows: list[tuple[str, str, float | None]] = [
            (M_ENDPOINTS, REPO, len(index.endpoints)),
            (M_CALLS, REPO, len(index.calls)),
            (M_MATCH_RATE, REPO, len(index.matches) / judged if judged else None),
            (M_BROKEN, REPO, len(index.broken_calls) if index.endpoints else None),
            (M_ORPHANS, REPO, len(index.orphan_endpoints) if index.calls else None),
            (M_LONELY, REPO, len(lonely) if has_producers and has_consumers else None),
        ]
        rows += [(M_BROKEN, file_id(p), n) for p, n in per_file.items()]
        rows += [(M_ORPHANS, file_id(p), len(g)) for p, g in orphans_by_file.items()]
        return StepResult(findings=fb.build(), metrics=metric_table(self.id, rows))
