"""BE-26 · Vergleich (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 26). Owned by BE-26.

Contract fixed by the backbone (the API and the ``compare`` handler call exactly these two functions):

- ``presets(git, head_sha)`` → compare presets for ``GET /projects/{pid}/compare-presets``
- ``compare(ctx)`` → ``Comparison`` model (stored in ``comparisons.data``)

Uses only domain logic and the stored artifacts of both analyses (Abschnitt 20); the rename map comes from the
GitPort. Modules: ``matching`` (findings incl. cycle overlap), ``scoring`` (waterfall, deltas, significance,
verdict), ``architecture`` (diff, growing edges, drift class), ``era`` (period comparison, AI-era panel),
``presets``, ``texts``, ``config``.
"""

from dataclasses import dataclass

from app.comparison.architecture import Side, diff, side
from app.comparison.config import CompareConfig, load_config
from app.comparison.era import EraInputs, indicators
from app.comparison.matching import match_findings
from app.comparison.presets import presets
from app.comparison.scoring import (
    delta,
    dimension_deltas,
    distribution_delta,
    metric_deltas,
    verdict_kind,
    waterfall,
)
from app.comparison.texts import DIMENSION_LABELS, DRIFT_LABELS, reasoning
from app.domain.models.analysis import (
    HotspotTable,
    NearDuplicateIndex,
    ProcessMetrics,
    StructureSummary,
    StyleProfile,
    SurvivalCurves,
)
from app.domain.models.comparison import Comparison, ComparisonSide, MetricDelta, Verdict
from app.domain.models.findings import FindingList
from app.domain.models.graph import CodeGraph, ModulePartition
from app.domain.models.history import CommitLog, RepoHead
from app.domain.models.metrics import MetricTable
from app.domain.models.parse import FunctionComplexityTable, UniversalIndex
from app.domain.models.scores import ScoreSet
from app.ports.artifacts import ArtifactReader
from app.ports.git import GitError, GitPort
from app.ports.services import LinkProvider

__all__ = ["ComparisonContext", "compare", "presets"]


@dataclass(frozen=True)
class ComparisonContext:
    base: ArtifactReader
    head: ArtifactReader
    base_analysis_id: str
    head_analysis_id: str
    git: GitPort | None
    """Rename map via ``git.diff_names(base_sha, head_sha)``; ``None`` for system comparisons."""
    links: LinkProvider
    preset: str | None
    seed: int
    locale: str = "de"


def _renames(git: GitPort | None, base: RepoHead | None, head: RepoHead | None) -> dict[str, str]:
    if git is None or base is None or head is None or base.sha == head.sha:
        return {}
    try:
        names = git.diff_names(base.sha, head.sha)
    except GitError:
        return {}
    return {n.old_path: n.path for n in names if n.status == "R" and n.old_path}


def _repo_metrics(
    reader: ArtifactReader, scores: ScoreSet, structure: StructureSummary | None
) -> dict[str, float | None]:
    values: dict[str, float | None] = {}
    for dim in scores.dimensions:
        for sub in dim.sub_ratings:
            values.setdefault(sub.metric_id, sub.value)
    for _key, table in sorted(reader.glob("metrics/*", MetricTable).items()):
        for row in table.rows:
            if row.entity_id == "repo:":
                values.setdefault(row.metric_id, row.value)
    if structure is not None:
        for name in (
            "propagation_cost_file",
            "propagation_cost_file_product",
            "code_share_in_module_cycles",
            "cross_module_edge_share",
            "conformance",
            "modularity_q",
            "ami",
        ):
            values.setdefault(f"structure.{name}", getattr(structure, name))
        values.setdefault("structure.module_cycle_count", float(structure.module_cycle_count))
        values.setdefault("structure.violation_count", float(structure.violation_count))
    return values


def _module_table(base: Side, head: Side, cfg: CompareConfig) -> tuple[MetricDelta, ...]:
    """Before/after per module; a module missing on one side is ``None`` ("nicht vergleichbar"), never 0."""
    rows: list[MetricDelta] = []

    def sites(s: Side, module: str, outgoing: bool) -> float | None:
        if module not in s.modules:
            return None
        return float(
            sum(w for (a, b), w in s.module_sites.items() if (a if outgoing else b) == module and a != b)
        )

    for module in sorted(base.modules | head.modules):

        def loc(s: Side, module: str = module) -> float | None:
            return float(s.module_loc[module]) if module in s.modules and module in s.module_loc else None

        def in_cycle(s: Side, module: str = module) -> float | None:
            return float(any(module in c for c in s.cycles)) if module in s.modules else None

        rows.append(delta("code_lines", loc(base), loc(head), cfg.relative_noise, entity_id=module))
        rows.append(
            delta(
                "outgoing_sites",
                sites(base, module, True),
                sites(head, module, True),
                cfg.relative_noise,
                entity_id=module,
            )
        )
        rows.append(
            delta(
                "incoming_sites",
                sites(base, module, False),
                sites(head, module, False),
                cfg.relative_noise,
                entity_id=module,
            )
        )
        rows.append(delta("in_module_cycle", in_cycle(base), in_cycle(head), 0.0, entity_id=module))
    return tuple(rows)


def _cross_sites(s: Side) -> float | None:
    return float(sum(w for (a, b), w in s.module_sites.items() if a != b)) if s.module_sites else None


def compare(ctx: ComparisonContext) -> Comparison:
    cfg = load_config()
    b, h = ctx.base, ctx.head
    scores_b, scores_h = b.get("scores", ScoreSet), h.get("scores", ScoreSet)
    head_b, head_h = b.maybe("repo.head", RepoHead), h.maybe("repo.head", RepoHead)
    findings_b, findings_h = b.maybe("findings.all", FindingList), h.maybe("findings.all", FindingList)
    structure_b = b.maybe("structure.summary", StructureSummary)
    structure_h = h.maybe("structure.summary", StructureSummary)
    side_b = side(b.maybe("model.graph", CodeGraph), b.maybe("model.modules", ModulePartition), structure_b)
    side_h = side(h.maybe("model.graph", CodeGraph), h.maybe("model.modules", ModulePartition), structure_h)

    renames = _renames(ctx.git, head_b, head_h)
    findings = match_findings(
        findings_b.findings if findings_b else (), findings_h.findings if findings_h else (), renames
    )
    arch = diff(side_b, side_h, findings, cfg)
    wf = waterfall(scores_b, scores_h)
    dims = dimension_deltas(scores_b, scores_h, cfg)
    kind, significant = verdict_kind(scores_b, scores_h, dims, cfg)

    kloc_b = sum(side_b.module_loc.values()) / 1000 or None
    kloc_h = sum(side_h.module_loc.values()) / 1000 or None
    metrics = metric_deltas(
        _repo_metrics(b, scores_b, structure_b), _repo_metrics(h, scores_h, structure_h), kloc_b, kloc_h, cfg
    )
    fn_b, fn_h = (
        b.maybe("complexity.functions", FunctionComplexityTable),
        h.maybe("complexity.functions", FunctionComplexityTable),
    )
    if fn_b is not None and fn_h is not None:
        metrics.append(
            distribution_delta(
                "function.ccn",
                [f.ccn for f in fn_b.functions],
                [f.ccn for f in fn_h.functions],
                cfg,
                ctx.seed,
            )
        )
        metrics.append(
            distribution_delta(
                "function.nloc",
                [f.nloc for f in fn_b.functions],
                [f.nloc for f in fn_h.functions],
                cfg,
                ctx.seed + 1,
            )
        )

    era = None
    if head_b is not None and head_h is not None and head_h.committer_date > head_b.committer_date:
        era = indicators(
            EraInputs(
                commits=h.maybe("history.commits", CommitLog),
                process=h.maybe("evolution.process", ProcessMetrics),
                survival=h.maybe("evolution.survival", SurvivalCurves),
                near_base=b.maybe("duplication.near", NearDuplicateIndex),
                near_head=h.maybe("duplication.near", NearDuplicateIndex),
                universal_base=b.maybe("universal.files", UniversalIndex),
                universal_head=h.maybe("universal.files", UniversalIndex),
                style_base=b.maybe("quality.style", StyleProfile),
                style_head=h.maybe("quality.style", StyleProfile),
                hotspots_base=b.maybe("evolution.hotspots", HotspotTable),
                hotspots_head=h.maybe("evolution.hotspots", HotspotTable),
                cross_share_base=structure_b.cross_module_edge_share if structure_b else None,
                cross_share_head=structure_h.cross_module_edge_share if structure_h else None,
                cross_sites_base=_cross_sites(side_b),
                cross_sites_head=_cross_sites(side_h),
            ),
            head_b.committer_date,
            head_h.committer_date,
            cfg,
        )

    loc = ctx.locale if ctx.locale in DIMENSION_LABELS else "de"
    top = sorted(
        (i for i in wf.items if i.contribution), key=lambda i: (-abs(i.contribution), i.dimension.value)
    )[:3]
    text = reasoning(
        loc,
        kind=kind,
        significant=significant,
        base_rating=wf.base_rating,
        head_rating=wf.head_rating,
        base_grade=scores_b.overall.grade.value,
        head_grade=scores_h.overall.grade.value,
        noise=cfg.relative_noise,
        top=[{"name": DIMENSION_LABELS[loc][i.dimension.value], "contribution": i.contribution} for i in top],
        drift=DRIFT_LABELS[loc][arch.drift_class],
        new_findings=sum(1 for f in findings if f.status == "new"),
        resolved_findings=sum(1 for f in findings if f.status == "resolved"),
    )
    compare_url = (
        ctx.links.compare_url("", head_b.sha, head_h.sha)
        if head_b is not None and head_h is not None and ctx.git is not None
        else None
    )
    return Comparison(
        base=ComparisonSide(
            analysis_id=ctx.base_analysis_id,
            commit_sha=head_b.sha if head_b else None,
            commit_date=head_b.committer_date if head_b else None,
            grade=scores_b.overall.grade,
            score=scores_b.overall.score,
        ),
        head=ComparisonSide(
            analysis_id=ctx.head_analysis_id,
            commit_sha=head_h.sha if head_h else None,
            commit_date=head_h.committer_date if head_h else None,
            grade=scores_h.overall.grade,
            score=scores_h.overall.score,
        ),
        preset=ctx.preset,
        verdict=Verdict(kind=kind, significant=significant, reasoning=text),
        waterfall=wf,
        dimension_deltas=dims,
        metric_deltas=tuple(metrics),
        findings=findings,
        architecture=arch,
        era=era,
        module_table=_module_table(side_b, side_h, cfg),
        compare_url=compare_url,
    )
