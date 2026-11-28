"""Shared helpers of the BE-22 steps: build the simulation model from the artifacts.

The scoring input is reconstructed from ``scores`` (sub-rating values) plus the risk profiles of
``complexity.profile`` – the same inputs ``analyze.scores`` (BE-21) used. Pre-rated dimensions (``rating:<d>``,
fixtures/imports) stay fixed: without sub-ratings a dimension has no metric a transformation could change.
CCR-0122 asks BE-21 to persist its ``ScoringInput`` so this reconstruction can go.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.domain.algorithms.stats import percentile_rank
from app.domain.grading import specs_from_catalog
from app.domain.ids import repo_id
from app.domain.models.analysis import (
    ClassDesignTable,
    CloneIndex,
    HotspotTable,
    KnowledgeSummary,
    RiskProfiles,
    StructureSummary,
    VulnTable,
)
from app.domain.models.common import Dimension
from app.domain.models.findings import Finding
from app.domain.models.graph import CodeGraph, EntityKind, ModulePartition
from app.domain.models.history import OwnershipTable
from app.domain.models.measures import MeasureType
from app.domain.models.metrics import MetricTable
from app.domain.models.rules import RuleCatalog
from app.domain.models.scores import GradingConfig, ScoreSet, ScoringInput
from app.domain.models.visual import CompactFileGraph
from app.domain.simulation import SimContext, Simulator
from app.domain.simulation.measures import EffortConfig, MeasureInputs, finding_files
from app.domain.simulation.simgraph import SimGraph
from app.pipeline.context import StepContext

PRE_RATED_PREFIX = "rating:"

CONTEXT_INPUTS: tuple[str, ...] = (
    "structure.summary",
    "model.graph",
    "model.modules",
    "design.classes",
    "duplication.clones",
    "security.vulns",
    "history.ownership",
    "evolution.hotspots",
    "view.filegraph",
    "metrics/analyze.blast_radius",
    "metrics/analyze.hotspots",
    "knowledge.summary",
    "complexity.profile",
)
"""Declared optional inputs (the contract's list plus ``knowledge.summary`` and ``complexity.profile``)."""


def scoring_input(scores: ScoreSet, profiles: RiskProfiles | None) -> ScoringInput:
    metrics: dict[str, float | None] = {}
    for dim in scores.dimensions:
        if dim.sub_ratings:
            for sub in dim.sub_ratings:
                metrics.setdefault(sub.metric_id, sub.value)
        elif dim.rating is not None:
            metrics[PRE_RATED_PREFIX + dim.dimension.value] = dim.rating
    repo = repo_id("")
    distributions: dict[str, tuple[float, ...]] = {}
    for profile in profiles.profiles if profiles else ():
        if profile.entity_id != repo or profile.is_surrogate or len(profile.buckets) < 4:
            continue
        buckets = sorted(profile.buckets, key=lambda b: b.lower)
        distributions[profile.metric_id] = tuple(b.share for b in buckets[-3:])
    contributors = {
        sub.metric_id: sub.contributors
        for dim in scores.dimensions
        for sub in dim.sub_ratings
        if sub.contributors
    }
    return ScoringInput(
        metrics=dict(sorted(metrics.items())),
        distributions=distributions,
        weights_profile=scores.weights_profile,
        contributors=dict(sorted(contributors.items())),
    )


def grading_config(scores: ScoreSet) -> GradingConfig:
    """Weights from the scored set (steps do not receive ``pipeline.yaml#grading``, CCR-0003); bands and cap
    rule are the contract defaults."""
    weights: dict[Dimension, float] = dict(scores.weights)
    return GradingConfig(weights={"app": weights, scores.weights_profile: weights})


def effort_config(rules: RuleCatalog) -> EffortConfig:
    grading = rules.grading.get("simulation.yaml")
    if grading is None:
        return EffortConfig()
    t = grading.thresholds

    def num(key: str, default: float) -> float:
        return float(t[key].value) if key in t else default

    d = EffortConfig()
    return EffortConfig(
        loc_per_point=num("effort_loc_per_point", d.loc_per_point),
        w_files=num("effort_w_files", d.w_files),
        w_fan_in=num("effort_w_fan_in", d.w_fan_in),
        w_refs=num("effort_w_refs", d.w_refs),
        s_max=num("effort_s_max", d.s_max),
        m_max=num("effort_m_max", d.m_max),
        base={mt: num(f"effort_base_{mt.value}", d.base.get(mt, 0.0)) for mt in MeasureType},
    )


@dataclass(frozen=True)
class Model:
    simulator: Simulator
    extra: MeasureInputs
    effort: EffortConfig
    reach: Callable[[Finding], float | None]
    churn: Callable[[Finding], float | None]
    filegraph: CompactFileGraph | None


def build_model(ctx: StepContext) -> Model:
    get = ctx.inputs.maybe
    scores = ctx.inputs.get("scores", ScoreSet)
    fg = get("view.filegraph", CompactFileGraph)
    graph_model = get("model.graph", CodeGraph)
    partition = get("model.modules", ModulePartition)
    structure = get("structure.summary", StructureSummary)
    clones = get("duplication.clones", CloneIndex)
    vulns = get("security.vulns", VulnTable)
    ownership = get("history.ownership", OwnershipTable)
    knowledge = get("knowledge.summary", KnowledgeSummary)
    classes = get("design.classes", ClassDesignTable)
    hotspots = get("evolution.hotspots", HotspotTable)

    file_loc: dict[str, int] = {}
    test_files: set[str] = set()
    entity_file: dict[str, str] = {}
    if graph_model is not None:
        parents = {e.id: e.parent_id for e in graph_model.entities}
        for e in graph_model.entities:
            if e.kind is EntityKind.FILE:
                loc = e.attributes.get("code_lines")
                if isinstance(loc, int | float) and not isinstance(loc, bool):
                    file_loc[e.id] = int(loc)
                if e.attributes.get("test") is True:
                    test_files.add(e.id)
            elif e.kind in (EntityKind.CLASS, EntityKind.INTERFACE, EntityKind.FUNCTION, EntityKind.METHOD):
                cur: str | None = e.id
                while cur is not None and not cur.startswith("file:"):
                    cur = parents.get(cur)
                if cur is not None:
                    entity_file[e.id] = cur
    if classes is not None:
        for c in classes.classes:
            entity_file.setdefault(c.class_id, f"file:{c.file_path}")
    if fg is not None:
        test_files.update(f"file:{fg.paths[i]}" for i in fg.tests)

    file_module: dict[str, str] = dict(partition.assignment) if partition else {}
    if fg is not None:
        for i, p in enumerate(fg.paths):
            file_module.setdefault(f"file:{p}", fg.modules[fg.module_of[i]])
    module_files: dict[str, list[str]] = {}
    for f, m in sorted(file_module.items()):
        if f not in test_files:
            module_files.setdefault(m, []).append(f)
    module_loc: dict[str, int] = {}
    if partition is not None:
        module_loc = {m.id: m.code_lines for m in partition.modules}
    for m, files in module_files.items():
        module_loc.setdefault(m, sum(file_loc.get(f, 0) for f in files))
    total_loc = sum(module_loc.values()) or sum(file_loc.values())

    fan_in: dict[str, int] = {}
    sim_graph: SimGraph | None = None
    if fg is not None:
        sim_graph = SimGraph(n=len(fg.paths), edges=fg.edges, module_of=fg.module_of)
        # fan-in = importing production files (tests adapt with the code and are not coordination effort)
        for a, b in sorted({(a, b) for a, b, _ in fg.edges if a != b}):
            if f"file:{fg.paths[a]}" in test_files:
                continue
            key = f"file:{fg.paths[b]}"
            fan_in[key] = fan_in.get(key, 0) + 1

    file_authors: dict[str, frozenset[str]] = {}
    if ownership is not None:
        file_authors = {
            f.file_id: frozenset(a.author_id for a in f.authors if a.is_author)
            for f in ownership.files
            if f.file_id not in test_files
        }

    context = SimContext(
        graph=sim_graph,
        paths=fg.paths if fg else (),
        modules=fg.modules if fg else (),
        file_loc=file_loc,
        module_loc=module_loc,
        module_files={m: tuple(fs) for m, fs in module_files.items()},
        file_module=file_module,
        test_files=frozenset(test_files),
        total_loc=total_loc,
        violation_count=structure.violation_count if structure else 0,
        clones={c.id: c for c in clones.clones} if clones else {},
        vulnerabilities=vulns.vulnerabilities if vulns else (),
        file_authors=file_authors,
        knowledge={m.module_id: m for m in knowledge.modules} if knowledge else {},
        fan_in=fan_in,
        entity_file=entity_file,
    )
    simulator = Simulator(
        context=context,
        base=scoring_input(scores, get("complexity.profile", RiskProfiles)),
        config=grading_config(scores),
        specs=specs_from_catalog(ctx.rules),
    )
    extra = MeasureInputs(
        class_components={c.class_id: c.lcom4_components for c in classes.classes} if classes else {},
        untested_hotspots=frozenset(h.file_id for h in hotspots.hotspots if h.has_tests is False)
        if hotspots
        else frozenset(),
    )

    # reach: blast radius percentile (D4), fallback fan-in; churn: 12-month revisions percentile
    blast = _file_values(ctx.inputs.maybe("metrics/analyze.blast_radius", MetricTable))
    reach_values = blast or {f: float(v) for f, v in fan_in.items()}
    if reach_values and fg is not None and not blast:
        for p in fg.paths:
            reach_values.setdefault(f"file:{p}", 0.0)
    churn_values = _file_values(ctx.inputs.maybe("metrics/analyze.hotspots", MetricTable), "revisions")
    if not churn_values and hotspots is not None:
        churn_values = {h.file_id: float(h.revisions) for h in hotspots.hotspots}

    def percentile(values: dict[str, float]) -> Callable[[Finding], float | None]:
        ordered = sorted(values.values())

        def pct(f: Finding) -> float | None:
            files = [x for x in finding_files(context, f) if x in values]
            if not files:
                return None
            return max(percentile_rank(ordered, values[x]) or 0.0 for x in files)

        return pct

    return Model(
        simulator, extra, effort_config(ctx.rules), percentile(reach_values), percentile(churn_values), fg
    )


def _file_values(table: MetricTable | None, needle: str = "") -> dict[str, float]:
    """Per-file values of a metric table (first metric that matches ``needle``)."""
    if table is None:
        return {}
    ids = sorted({r.metric_id for r in table.rows if needle in r.metric_id})
    if not ids:
        return {}
    return {
        r.entity_id: r.value
        for r in table.rows
        if r.metric_id == ids[0] and r.entity_id.startswith("file:") and r.value is not None
    }
