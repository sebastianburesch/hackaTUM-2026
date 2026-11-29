"""BE-26 · Comparison of two commits (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 26). Owned by BE-26.

Both sides are snapshots of ONE analysis: the timeline snapshots and HEAD were analysed with the same pipeline, so a
comparison is a pure, synchronous projection of stored artefacts (no new analysis, no job). Only artefacts that
exist at every snapshot are compared (snapshot-scope producers), so HEAD and older snapshots stay comparable.

- ``options(reader, snapshots, scores_at)`` → the comparable commits and presets (``GET /compare/options``)
- ``compare(ctx)`` → ``Comparison`` (``GET /compare?base=&head=``)

Modules: ``matching`` (findings incl. cycle overlap), ``scoring`` (waterfall, deltas, significance, verdict),
``architecture`` (diff, growing edges, drift class), ``era`` (period comparison, AI-era panel), ``texts``, ``config``.
"""

from collections import Counter
from dataclasses import dataclass

from app.comparison.architecture import Side, diff, side
from app.comparison.config import CompareConfig, load_config
from app.comparison.era import EraInputs, indicators
from app.comparison.matching import match_findings
from app.comparison.scoring import (
    delta,
    dimension_deltas,
    distribution_delta,
    metric_deltas,
    verdict_kind,
    waterfall,
)
from app.comparison.texts import DIMENSION_LABELS, DRIFT_LABELS, reasoning
from app.contracts.stages import Scope
from app.contracts.steps import STEP_SPEC_BY_ID
from app.domain.models.analysis import ProcessMetrics, StructureSummary, StyleProfile, SurvivalCurves
from app.domain.models.architecture import ArchitectureModel
from app.domain.models.common import Direction
from app.domain.models.comparison import (
    CompareOptions,
    ComparePresetOption,
    CompareSnapshot,
    Comparison,
    ComparisonSide,
    FindingCounts,
    MetricDelta,
    Verdict,
)
from app.domain.models.findings import Finding, FindingList
from app.domain.models.graph import CodeGraph, ModulePartition
from app.domain.models.history import CommitLog
from app.domain.models.metrics import MetricTable
from app.domain.models.parse import FunctionComplexityTable
from app.domain.models.rules import RuleCatalog
from app.domain.models.scores import ScoreSet
from app.domain.models.timeline import SnapshotList, SnapshotRef
from app.ports.artifacts import ArtifactReader
from app.ports.git import GitError, GitPort
from app.ports.services import LinkProvider

__all__ = ["ComparisonContext", "compare", "options"]

REPO = "repo:"

GROUPS: dict[str, str] = {
    "be-01": "history",
    "be-02": "size",
    "be-08": "dependencies",
    "be-09": "structure",
    "be-10": "architecture",
    "be-11": "structure",
    "be-12": "design",
    "be-13": "complexity",
    "be-14": "change",
    "be-15": "knowledge",
    "be-16": "quality",
    "be-17": "tests",
    "be-18": "security",
    "be-19": "contracts",
    "be-21": "areas",
    "backbone": "size",
}
"""Module of a catalog metric → topic of the side-by-side table."""

STRUCTURE_FIELDS: dict[str, tuple[str, Direction]] = {
    "propagation_cost_file": ("Propagation cost (files)", Direction.LOWER_IS_BETTER),
    "propagation_cost_file_product": ("Propagation cost (production files)", Direction.LOWER_IS_BETTER),
    "code_share_in_module_cycles": ("Code share in module cycles", Direction.LOWER_IS_BETTER),
    "cross_module_edge_share": ("Share of cross-module dependencies", Direction.LOWER_IS_BETTER),
    "conformance": ("Architecture conformance", Direction.HIGHER_IS_BETTER),
    "modularity_q": ("Modularity Q", Direction.HIGHER_IS_BETTER),
    "ami": ("Adjusted mutual information (folders vs. modules)", Direction.HIGHER_IS_BETTER),
    "module_cycle_count": ("Module cycles", Direction.LOWER_IS_BETTER),
    "violation_count": ("Architecture violations", Direction.LOWER_IS_BETTER),
}


def snapshot_key(key: str) -> bool:
    """``metrics/<step>`` / ``findings/<step>`` of a snapshot-scope step (present at every snapshot)."""
    spec = STEP_SPEC_BY_ID.get(key.split("/", 1)[1])
    return spec is not None and spec.scope is Scope.SNAPSHOT


@dataclass(frozen=True)
class ComparisonContext:
    base: ArtifactReader
    """Reader at the base snapshot (falls back to history-scope artefacts of the analysis)."""
    head: ArtifactReader
    analysis_id: str
    base_snapshot: SnapshotRef
    head_snapshot: SnapshotRef
    git: GitPort | None
    """Rename map via ``git.diff_names(base_sha, head_sha)``; ``None`` without a mirror."""
    links: LinkProvider
    rules: RuleCatalog
    seed: int


def options(reader: ArtifactReader, analysis_id: str) -> CompareOptions:
    """The comparable commits (timeline snapshots with stored scores, HEAD last) and the presets."""
    snapshots = reader.maybe("repo.snapshots", SnapshotList)
    usable: list[CompareSnapshot] = []
    for snap in snapshots.snapshots if snapshots else ():
        scores = reader.at(snap.sha).maybe("scores", ScoreSet)
        if scores is None:
            continue
        usable.append(
            CompareSnapshot(
                sha=snap.sha,
                date=snap.date,
                label=snap.label,
                markers=snap.markers,
                is_head=snap.is_head,
                score=scores.overall.score,
            )
        )
    presets: list[ComparePresetOption] = []
    head = next((s for s in usable if s.is_head), None)
    older = [s for s in usable if not s.is_head]
    if head is not None and older:
        cutoff = next((s for s in reversed(older) if "cutoff" in s.markers), None)
        if cutoff is not None:
            presets.append(
                ComparePresetOption(
                    id="ai-era",
                    label=f"Before/after AI ({cutoff.label or 'cutoff'})",
                    base_sha=cutoff.sha,
                    head_sha=head.sha,
                )
            )
        tag = next((s for s in reversed(older) if "tag" in s.markers), None)
        if tag is not None:
            presets.append(
                ComparePresetOption(
                    id="tag", label=f"Last tag ({tag.label}) → HEAD", base_sha=tag.sha, head_sha=head.sha
                )
            )
        presets.append(
            ComparePresetOption(
                id="previous", label="Previous snapshot → HEAD", base_sha=older[-1].sha, head_sha=head.sha
            )
        )
        if len(older) > 1:
            presets.append(
                ComparePresetOption(
                    id="first", label="Oldest snapshot → HEAD", base_sha=older[0].sha, head_sha=head.sha
                )
            )
    return CompareOptions(analysis_id=analysis_id, snapshots=tuple(usable), presets=tuple(presets))


def _renames(git: GitPort | None, base: str, head: str) -> dict[str, str]:
    if git is None or base == head:
        return {}
    try:
        names = git.diff_names(base, head)
    except GitError:
        return {}
    return {n.old_path: n.path for n in names if n.status == "R" and n.old_path}


def _findings(reader: ArtifactReader) -> tuple[Finding, ...]:
    """Findings of the snapshot-scope steps at this snapshot (deduplicated by fingerprint, stable order)."""
    by_fp: dict[str, Finding] = {}
    for key in reader.keys("findings/*"):
        if snapshot_key(key):
            for finding in reader.get(key, FindingList).findings:
                by_fp.setdefault(finding.fingerprint, finding)
    return tuple(by_fp[fp] for fp in sorted(by_fp))


def _repo_metrics(reader: ArtifactReader, structure: StructureSummary | None) -> dict[str, float | None]:
    values: dict[str, float | None] = {}
    for key in reader.keys("metrics/*"):
        if not snapshot_key(key):
            continue
        for row in reader.get(key, MetricTable).rows:
            if row.entity_id == REPO:
                values.setdefault(row.metric_id, row.value)
    if structure is not None:
        for name in STRUCTURE_FIELDS:
            raw = getattr(structure, name)
            values[f"structure.{name}"] = None if raw is None else float(raw)
    return values


def _describe(deltas: list[MetricDelta], rules: RuleCatalog, cfg: CompareConfig) -> tuple[MetricDelta, ...]:
    """Name, unit, direction and topic from the metric catalog; ``improved`` outside the noise band."""
    result = []
    for d in deltas:
        definition = rules.metrics.get(d.metric_id)
        if d.metric_id.startswith("structure."):
            name, direction = STRUCTURE_FIELDS.get(
                d.metric_id.removeprefix("structure."), (d.metric_id, None)
            )
            unit, group = None, "structure"
        elif definition is not None:
            name, direction, unit = definition.name, definition.direction, definition.unit
            group = GROUPS.get(definition.module, "other")
        else:
            name, direction, unit, group = d.metric_id, None, None, "other"
        improved: bool | None = None
        if (
            d.delta is not None
            and not d.within_noise
            and direction
            in (
                Direction.HIGHER_IS_BETTER,
                Direction.LOWER_IS_BETTER,
            )
        ):
            improved = (d.delta > 0) == (direction is Direction.HIGHER_IS_BETTER)
        result.append(
            d.model_copy(
                update={
                    "name": name,
                    "unit": unit,
                    "direction": direction,
                    "group": group,
                    "improved": improved,
                }
            )
        )
    return tuple(sorted(result, key=lambda d: (d.group or "", d.name or d.metric_id, d.metric_id)))


def _module_table(base: Side, head: Side, cfg: CompareConfig) -> tuple[MetricDelta, ...]:
    """Before/after per module; a module missing on one side is ``None`` ("not comparable"), never 0."""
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
    structure_b = b.maybe("structure.summary", StructureSummary)
    structure_h = h.maybe("structure.summary", StructureSummary)
    side_b = side(b.maybe("model.graph", CodeGraph), b.maybe("model.modules", ModulePartition), structure_b)
    side_h = side(h.maybe("model.graph", CodeGraph), h.maybe("model.modules", ModulePartition), structure_h)
    base_sha, head_sha = ctx.base_snapshot.sha, ctx.head_snapshot.sha

    found_b, found_h = _findings(b), _findings(h)
    by_fp = {f.fingerprint: f for f in (*found_b, *found_h)}
    findings = tuple(
        f.model_copy(
            update={
                "severity": (found.severity.value if (found := by_fp.get(f.fingerprint)) else None),
                "dimension": found.dimension if found else None,
            }
        )
        for f in match_findings(found_b, found_h, _renames(ctx.git, base_sha, head_sha))
    )
    arch = diff(side_b, side_h, findings, cfg)
    style_b = b.maybe("model.architecture", ArchitectureModel)
    style_h = h.maybe("model.architecture", ArchitectureModel)
    arch = arch.model_copy(
        update={
            "base_style": style_b.style if style_b else None,
            "head_style": style_h.style if style_h else None,
            "base_style_confidence": style_b.confidence if style_b else None,
            "head_style_confidence": style_h.confidence if style_h else None,
        }
    )
    wf = waterfall(scores_b, scores_h)
    dims = tuple(
        d.model_copy(
            update={
                "direction": Direction.HIGHER_IS_BETTER,
                "group": "areas",
                "improved": (d.delta > 0) if d.delta is not None and not d.within_noise else None,
            }
        )
        for d in dimension_deltas(scores_b, scores_h, cfg)
    )
    kind, significant = verdict_kind(scores_b, scores_h, dims, cfg)

    kloc_b = sum(side_b.module_loc.values()) / 1000 or None
    kloc_h = sum(side_h.module_loc.values()) / 1000 or None
    metrics = metric_deltas(_repo_metrics(b, structure_b), _repo_metrics(h, structure_h), kloc_b, kloc_h, cfg)
    fn_b = b.maybe("complexity.functions", FunctionComplexityTable)
    fn_h = h.maybe("complexity.functions", FunctionComplexityTable)
    if fn_b is not None and fn_h is not None:
        metrics.append(
            distribution_delta(
                "ccn", [f.ccn for f in fn_b.functions], [f.ccn for f in fn_h.functions], cfg, ctx.seed
            )
        )
        metrics.append(
            distribution_delta(
                "unit_nloc",
                [f.nloc for f in fn_b.functions],
                [f.nloc for f in fn_h.functions],
                cfg,
                ctx.seed + 1,
            )
        )

    era = None
    if ctx.head_snapshot.date > ctx.base_snapshot.date:
        era = indicators(
            EraInputs(
                commits=h.maybe("history.commits", CommitLog),
                process=h.maybe("evolution.process", ProcessMetrics),
                survival=h.maybe("evolution.survival", SurvivalCurves),
                style_base=b.maybe("quality.style", StyleProfile),
                style_head=h.maybe("quality.style", StyleProfile),
                hotspots_base=None,
                hotspots_head=None,
                cross_share_base=structure_b.cross_module_edge_share if structure_b else None,
                cross_share_head=structure_h.cross_module_edge_share if structure_h else None,
                cross_sites_base=_cross_sites(side_b),
                cross_sites_head=_cross_sites(side_h),
            ),
            ctx.base_snapshot.date,
            ctx.head_snapshot.date,
            cfg,
        )

    counts = Counter(f.status for f in findings)
    top = sorted(
        (i for i in wf.items if i.contribution), key=lambda i: (-abs(i.contribution), i.dimension.value)
    )[:3]
    text = reasoning(
        kind=kind,
        significant=significant,
        base_score=wf.base_score,
        head_score=wf.head_score,
        noise=cfg.relative_noise,
        top=[{"name": DIMENSION_LABELS[i.dimension.value], "contribution": i.contribution} for i in top],
        drift=DRIFT_LABELS[arch.drift_class],
        new_findings=counts["new"],
        resolved_findings=counts["resolved"],
    )
    return Comparison(
        base=ComparisonSide(
            analysis_id=ctx.analysis_id,
            commit_sha=base_sha,
            commit_date=ctx.base_snapshot.date,
            label=ctx.base_snapshot.label,
            score=scores_b.overall.score,
        ),
        head=ComparisonSide(
            analysis_id=ctx.analysis_id,
            commit_sha=head_sha,
            commit_date=ctx.head_snapshot.date,
            label=ctx.head_snapshot.label,
            score=scores_h.overall.score,
        ),
        verdict=Verdict(kind=kind, significant=significant, reasoning=text),
        waterfall=wf,
        dimension_deltas=dims,
        metric_deltas=_describe(metrics, ctx.rules, cfg),
        findings=findings,
        finding_counts=FindingCounts(
            new=counts["new"],
            resolved=counts["resolved"],
            changed=counts["changed"],
            persisting=counts["persisting"],
        ),
        architecture=arch,
        era=era,
        module_table=_module_table(side_b, side_h, cfg),
        compare_url=ctx.links.compare_url("", base_sha, head_sha) if ctx.git is not None else None,
    )
