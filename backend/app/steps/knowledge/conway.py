"""``analyze.conway`` (BE-15): socio-technical congruence on module level (Cataldo et al. 2008), a proxy.

- TA (author × module): the author changed a file of the module in the window.
- TD (module × module): code dependencies between modules from ``model.graph`` (imports, calls, type use,
  inheritance); without a graph, modules changed together in ≥ ``min_cochange_commits`` commits (reduced).
  The diagonal is set: people working on the same module need to coordinate, too.
- CR = TA · TD · TAᵀ, binarised, without the diagonal: author pairs that *should* coordinate.
- CA (proxy for actual coordination): author pairs that changed the same module within 30 days of each other.
- Congruence = |CR ∧ CA| / |CR|.

KNO-003 (Conway gap): two dependent modules whose author groups are disjoint and of whose required author pairs
fewer than ``gap_coverage`` coordinated (heuristic:be-15). No mailing lists or issue trackers are read, so CA
is a proxy; the UI says so.
"""

from collections import Counter
from collections.abc import Iterable
from datetime import UTC
from itertools import combinations
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.ids import file_id
from app.domain.models.common import CodeSpan
from app.domain.models.graph import CodeGraph, Edge, EdgeKind, ModulePartition
from app.domain.models.history import CommitLog
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.knowledge._common import (
    REPO,
    fact,
    metric_table,
    path_span,
    pct,
    r6,
    reduced,
    relevant_commits,
    rename_map,
    touched,
)

Pair = tuple[str, str]

_DEPENDENCY_KINDS = (
    EdgeKind.IMPORTS,
    EdgeKind.CALLS,
    EdgeKind.REFERENCES,
    EdgeKind.USES_TYPE,
    EdgeKind.INHERITS,
)


class ConwayParams(StepParams):
    window_days: int = Field(default=365, ge=1)
    exclude_bots: bool = True
    coordination_days: int = Field(default=30, ge=1)
    """CA proxy: both authors changed the same module within 30 days."""
    gap_coverage: float = Field(default=0.5, gt=0.0, le=1.0)
    """heuristic:be-15 – KNO-003 below 50 % coordinated author pairs (and disjoint author groups)."""
    min_cochange_commits: int = Field(default=3, ge=1)
    """Fallback TD without ``model.graph``."""
    max_edges_per_finding: int = Field(default=10, ge=1)
    max_findings: int = Field(default=5, ge=0)


def _pair(a: str, b: str) -> Pair:
    return (a, b) if a < b else (b, a)


def module_dependencies(graph: CodeGraph, partition: ModulePartition) -> dict[Pair, list[Edge]]:
    """Undirected module pair (m ≠ n) → the code edges between them (entities resolved to their file)."""
    parents = {e.id: e.parent_id for e in graph.entities}
    assignment = partition.assignment
    known = {m.id for m in partition.modules}

    def module_of(entity: str) -> str | None:
        current: str | None = entity
        for _ in range(16):  # hierarchy depth is bounded (module → dir → file → class → method)
            if current is None:
                return None
            if current in known:
                return current
            if current in assignment:
                return assignment[current]
            current = parents.get(current)
        return None

    result: dict[Pair, list[Edge]] = {}
    for edge in graph.edges_of_kind(*_DEPENDENCY_KINDS):
        a, b = module_of(edge.source), module_of(edge.target)
        if a is not None and b is not None and a != b:
            result.setdefault(_pair(a, b), []).append(edge)
    for edges in result.values():
        edges.sort(key=lambda e: (-e.weight, e.id))
    return result


def coordinated_pairs(events: dict[str, list[tuple[int, str]]], days: int) -> set[Pair]:
    """CA proxy: author pairs with changes to the same module at most ``days`` apart. ``events`` maps a module
    to (day number, author) tuples."""
    pairs: set[Pair] = set()
    for items in events.values():
        ordered = sorted(set(items))
        for i, (day_a, author_a) in enumerate(ordered):
            for day_b, author_b in ordered[i + 1 :]:
                if day_b - day_a > days:
                    break
                if author_a != author_b:
                    pairs.add(_pair(author_a, author_b))
    return pairs


def required_pairs(a_authors: Iterable[str], b_authors: Iterable[str]) -> set[Pair]:
    return {_pair(a, b) for a in a_authors for b in b_authors if a != b}


@register_step
class ConwayStep(PipelineStep):
    id: ClassVar[str] = "analyze.conway"
    module_id: ClassVar[str] = "be-15"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits", "model.modules")
    optional_requires: ClassVar[tuple[str, ...]] = ("model.graph", "history.ownership")
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.conway", "findings/analyze.conway")
    Params: ClassVar[type[StepParams]] = ConwayParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ConwayParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        partition = ctx.inputs.get("model.modules", ModulePartition)
        graph = ctx.inputs.maybe("model.graph", CodeGraph)
        assignment = partition.assignment
        renames = rename_map(log)
        end = ctx.clock.now()

        authors_of: dict[str, set[str]] = {}
        files_of: dict[str, Counter[str]] = {}
        events: dict[str, list[tuple[int, str]]] = {}
        cochange: Counter[Pair] = Counter()
        for commit in relevant_commits(log, params.exclude_bots, end, params.window_days):
            day = commit.committer_date.astimezone(UTC).date().toordinal()
            modules: set[str] = set()
            for path in touched(commit, renames):
                module = assignment.get(file_id(path))
                if module is None:
                    continue
                modules.add(module)
                files_of.setdefault(module, Counter())[path] += 1
            for module in modules:
                authors_of.setdefault(module, set()).add(commit.author_id)
                events.setdefault(module, []).append((day, commit.author_id))
            cochange.update(combinations(sorted(modules), 2))

        if graph is not None:
            dependencies = module_dependencies(graph, partition)
        else:
            dependencies = {p: [] for p, n in cochange.items() if n >= params.min_cochange_commits}
        actual = coordinated_pairs(events, params.coordination_days)

        required: set[Pair] = set()
        per_module_required: dict[str, set[Pair]] = {}
        for module, authors in authors_of.items():
            pairs = required_pairs(authors, authors)
            required |= pairs
            per_module_required.setdefault(module, set()).update(pairs)
        gaps: list[tuple[Pair, set[Pair], float]] = []
        for (a, b), _edges in sorted(dependencies.items()):
            pairs = required_pairs(authors_of.get(a, ()), authors_of.get(b, ()))
            required |= pairs
            per_module_required.setdefault(a, set()).update(pairs)
            per_module_required.setdefault(b, set()).update(pairs)
            a_authors, b_authors = authors_of.get(a, set()), authors_of.get(b, set())
            if pairs and not (a_authors & b_authors):
                coverage = len(pairs & actual) / len(pairs)
                if coverage < params.gap_coverage:
                    gaps.append(((a, b), pairs, coverage))

        congruence = r6(len(required & actual) / len(required)) if required else None
        rows: list[tuple[str, str, float | None]] = [
            ("socio_technical_congruence", REPO, congruence),
            ("conway_gaps", REPO, float(len(gaps))),
        ]
        for module, pairs in sorted(per_module_required.items()):
            rows.append(("module_congruence", module, len(pairs & actual) / len(pairs) if pairs else None))

        names = {m.id: m.name for m in partition.modules}
        weight = {p: sum(e.weight for e in edges) for p, edges in dependencies.items()}
        gaps.sort(key=lambda g: (g[2], -weight[g[0]], -len(g[1]), g[0]))
        fb = ctx.findings.for_step(self)
        for (a, b), pairs, coverage in gaps[: params.max_findings]:
            edges = dependencies[(a, b)][: params.max_edges_per_finding]
            spans: tuple[CodeSpan, ...] = tuple(
                path_span(ctx, path)
                for module in (a, b)
                for path, _n in sorted(files_of[module].items(), key=lambda x: (-x[1], x[0]))[:1]
            )
            facts = (
                fact(
                    self,
                    "module_congruence",
                    a,
                    r6(coverage),
                    f"{pct(coverage)} of {len(pairs)} necessary coordination pairs worked on the same module close in time "
                    "gearbeitet",
                    unit="ratio",
                    spans=spans,
                ),
            )
            fb.add(
                rule_id="KNO-003",
                entities=(a, b),
                edges=edges,
                facts=facts,
                template_vars={
                    "a_name": names.get(a, a),
                    "b_name": names.get(b, b),
                    "dependencies": len(dependencies[(a, b)]) if graph is not None else None,
                    "a_authors": len(authors_of[a]),
                    "b_authors": len(authors_of[b]),
                    "coverage": r6(coverage),
                    "days": params.coordination_days,
                },
                primary_span=spans[0] if spans else None,
            )
        notes = []
        if graph is None:
            notes.append("no code graph (model.graph): module dependencies approximated by co-changes")
        if congruence is None:
            notes.append("no author pairs that need to coordinate in the window")
        return StepResult(
            findings=fb.build(),
            metrics=metric_table(self.id, rows),
            coverage=reduced(self, "; ".join(notes)) if notes else None,
            artifacts={},
        )
