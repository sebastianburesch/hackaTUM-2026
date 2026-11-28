"""``analyze.change_coupling`` (BE-14, D1 hidden coupling): co-change pairs without a dependency path
(Gall et al. 1998; Zimmermann et al. 2005; Wong et al. 2011)."""

from collections import defaultdict, deque
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.graph import CodeGraph, EdgeKind, EntityKind, ModulePartition
from app.domain.models.history import CoChangePair, CoChangeTable
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.evolution._common import REPO, fact, file_span, metric_table, pct, r6

_STRUCTURAL = frozenset(
    {EdgeKind.IMPORTS, EdgeKind.REFERENCES, EdgeKind.INHERITS, EdgeKind.CALLS, EdgeKind.USES_TYPE}
)


def file_adjacency(graph: CodeGraph) -> tuple[set[str], dict[str, set[str]]]:
    """Undirected file-level dependency graph: symbol edges are lifted to their files via ``parent_id``."""
    entities = {e.id: e for e in graph.entities}
    files = {e.id for e in graph.entities if e.kind == EntityKind.FILE}

    def file_of(entity_id: str) -> str | None:
        current: str | None = entity_id
        for _ in range(16):
            if current is None or current in files:
                return current
            entity = entities.get(current)
            current = entity.parent_id if entity else None
        return None

    adjacency: dict[str, set[str]] = defaultdict(set)
    for edge in graph.edges:
        if edge.kind not in _STRUCTURAL:
            continue
        a, b = file_of(edge.source), file_of(edge.target)
        if a and b and a != b:
            adjacency[a].add(b)
            adjacency[b].add(a)
    return files, adjacency


def distance(adjacency: dict[str, set[str]], a: str, b: str, limit: int) -> int | None:
    """Undirected BFS distance from ``a`` to ``b``, ``None`` if larger than ``limit``."""
    seen, queue = {a}, deque([(a, 0)])
    while queue:
        node, d = queue.popleft()
        if node == b:
            return d
        if d == limit:
            continue
        for nxt in sorted(adjacency.get(node, ())):
            if nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, d + 1))
    return None


class ChangeCouplingParams(StepParams):
    min_degree: float = Field(default=0.3, ge=0.0, le=1.0)
    """[POC] degree of coupling ≥ 0.3 ..."""
    min_coupling_min: float = Field(default=0.5, ge=0.0, le=1.0)
    """... or coupling ≥ 0.5 relative to the less frequently changed file."""
    max_distance: int = Field(default=2, ge=0)
    """Hidden = no dependency path of length ≤ 2 [POC]."""
    max_findings: int = Field(default=5, ge=0)


@register_step
class ChangeCouplingStep(PipelineStep):
    id: ClassVar[str] = "analyze.change_coupling"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.cochange", "model.graph")
    optional_requires: ClassVar[tuple[str, ...]] = ("model.modules",)
    provides: ClassVar[tuple[str, ...]] = (
        "metrics/analyze.change_coupling",
        "findings/analyze.change_coupling",
    )
    Params: ClassVar[type[StepParams]] = ChangeCouplingParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ChangeCouplingParams)
        cochange = ctx.inputs.get("history.cochange", CoChangeTable)
        files, adjacency = file_adjacency(ctx.inputs.get("model.graph", CodeGraph))
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        assignment = partition.assignment if partition else {}
        coupled = [
            p
            for p in cochange.pairs
            if p.a in files
            and p.b in files
            and (p.degree >= params.min_degree or p.coupling_min >= params.min_coupling_min)
        ]
        hidden: list[CoChangePair] = [
            p for p in coupled if distance(adjacency, p.a, p.b, params.max_distance) is None
        ]

        def cross(p: CoChangePair) -> bool:
            ma, mb = assignment.get(p.a), assignment.get(p.b)
            return ma is not None and mb is not None and ma != mb

        hidden.sort(key=lambda p: (not cross(p), -p.degree, -p.shared_revisions, p.a, p.b))
        partners: dict[str, int] = defaultdict(int)
        for p in hidden:
            partners[p.a] += 1
            partners[p.b] += 1
        share = r6(len(hidden) / len(coupled)) if coupled else None
        rows: list[tuple[str, str, float | None]] = [
            ("hidden_coupling_share", REPO, share),
            ("hidden_coupling_pairs", REPO, float(len(hidden))),
        ]
        rows += [("hidden_coupling_partners", f, float(n)) for f, n in partners.items()]
        fb = ctx.findings.for_step(self)
        for p in hidden[: params.max_findings]:
            a, b = p.a.removeprefix("file:"), p.b.removeprefix("file:")
            spans = (file_span(a, 1, ctx.commit_sha), file_span(b, 1, ctx.commit_sha))
            facts = (
                fact(
                    self,
                    "hidden_coupling_partners",
                    p.a,
                    partners[p.a],
                    f"{p.shared_revisions} gemeinsame Änderungen, Kopplungsgrad {pct(p.degree)}",
                    spans=spans,
                ),
            )
            fb.add(
                rule_id="EVO-002",
                entities=(p.a, p.b),
                facts=facts,
                primary_span=spans[0],
                template_vars={
                    "a": a,
                    "b": b,
                    "a_name": a.rsplit("/", 1)[-1],
                    "b_name": b.rsplit("/", 1)[-1],
                    "shared": p.shared_revisions,
                    "degree": p.degree,
                    "cross_module": cross(p),
                },
            )
        return StepResult(findings=fb.build(), metrics=metric_table(self.id, rows))
