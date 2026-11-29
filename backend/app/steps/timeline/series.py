"""``analyze.timeline`` (BE-25, phase C): metric series over the timeline snapshots and HEAD.

Every snapshot is read through ``ctx.inputs.at(sha)``; only artifacts of *snapshot-scope* producers are used, so
that HEAD (which additionally has head-scope metrics) and the older snapshots stay comparable. Count-like values
are normalized to the code size [POC]. Score points are the BE-21 scores of each snapshot (the same grading
function). Module values come from the module rows of the snapshot metric tables plus code lines per module.
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from functools import cache
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.stats import jaccard
from app.domain.ids import file_id
from app.domain.models.analysis import ProcessMetrics, StructureSummary
from app.domain.models.architecture import ArchitectureModel
from app.domain.models.findings import FindingList
from app.domain.models.graph import ModulePartition
from app.domain.models.metrics import MetricTable
from app.domain.models.parse import LocTable
from app.domain.models.scores import ScoreSet
from app.domain.models.timeline import (
    EventMarker,
    SeriesPoint,
    SnapshotList,
    SnapshotRef,
    StyleFit,
    StyleSnapshot,
    TimelineSeries,
    TimelineSeriesSet,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.artifacts import ArtifactReader
from app.steps.timeline._common import (
    COUNT_UNITS,
    PER_KLOC,
    PROCESS_FIELDS,
    STRUCTURE_FIELDS,
    cutoff_datetime,
    cutoff_label,
    r6,
)

REPO = "repo:"
SeriesKey = tuple[str, str, str | None]
"""(metric_id, entity_id, normalization)."""


@cache
def _snapshot_step_ids() -> frozenset[str]:
    from app.steps import all_steps

    return frozenset(cls.id for cls in all_steps() if cls.scope is Scope.SNAPSHOT)


def snapshot_step(key: str) -> bool:
    """``metrics/<step>`` / ``findings/<step>`` of a snapshot-scope step (present at every snapshot)."""
    return key.split("/", 1)[1] in _snapshot_step_ids()


def match_cycle(reference: tuple[str, ...], cycles: Iterable[tuple[str, ...]]) -> tuple[str, ...] | None:
    """The cycle with the highest Jaccard similarity of the member sets; ties: more shared members, then the
    sorted members (BE-26 ``cyclePredecessor``). ``None`` without any overlap."""
    best: tuple[float, int, tuple[str, ...]] | None = None
    ref = set(reference)
    for members in cycles:
        shared = len(ref & set(members))
        if shared == 0:
            continue
        candidate = (jaccard(ref, members), shared, members)
        if (
            best is None
            or (candidate[0], candidate[1]) > (best[0], best[1])
            or ((candidate[0], candidate[1]) == (best[0], best[1]) and members < best[2])
        ):
            best = candidate
    return best[2] if best is not None else None


def process_month(process: ProcessMetrics | None, when: datetime) -> dict[str, float | None]:
    """Process values of the latest month up to the snapshot date."""
    if process is None:
        return {}
    month = f"{when.year:04d}-{when.month:02d}"
    candidates = [m for m in process.months if m.month <= month]
    if not candidates:
        return {}
    latest = max(candidates, key=lambda m: m.month)
    return {name: getattr(latest, name) for name in PROCESS_FIELDS}


def style_snapshot(snap: SnapshotRef, architecture: ArchitectureModel) -> StyleSnapshot:
    """The recognized template of a snapshot with the other candidates, best fit first."""
    others = sorted(
        (a for a in architecture.alternatives if a.style != architecture.style),
        key=lambda a: (-a.fit, a.style),
    )
    return StyleSnapshot(
        snapshot_sha=snap.sha,
        date=snap.date,
        style=architecture.style,
        confidence=r6(architecture.confidence),
        alternatives=tuple(StyleFit(style=a.style, fit=r6(a.fit)) for a in others),
    )


class TimelineParams(StepParams):
    max_cycles: int = Field(default=10, ge=0)


@register_step
class TimelineStep(PipelineStep):
    id: ClassVar[str] = "analyze.timeline"
    module_id: ClassVar[str] = "be-25"
    stage = Stage.ANALYZE
    scope = Scope.HISTORY
    version: ClassVar[str] = "2"
    requires: ClassVar[tuple[str, ...]] = ("repo.snapshots",)
    optional_requires: ClassVar[tuple[str, ...]] = ("scores", "evolution.process", "structure.summary")
    snapshot_requires: ClassVar[tuple[str, ...]] = (
        "scores",
        "metrics/*",
        "structure.summary",
        "contracts.index",
        "metrics.loc",
        "findings/*",
        "model.modules",
        "model.architecture",
    )
    analysis_kinds: ClassVar[frozenset[str]] = frozenset({"repo"})
    provides: ClassVar[tuple[str, ...]] = ("timeline.series",)
    Params: ClassVar[type[StepParams]] = TimelineParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, TimelineParams)
        snapshots = ctx.inputs.get("repo.snapshots", SnapshotList)
        process = ctx.inputs.maybe("evolution.process", ProcessMetrics)
        processed = set(ctx.inputs.snapshots())
        usable = [s for s in snapshots.snapshots if s.sha in processed]

        units = {m.id: m.unit for m in ctx.rules.metrics.values()}
        values: dict[SeriesKey, dict[str, float | None]] = defaultdict(dict)
        cycles_at: dict[str, tuple[tuple[str, ...], ...] | None] = {}
        styles: list[StyleSnapshot] = []
        for snap in usable:
            reader = ctx.inputs.at(snap.sha)
            self._collect(reader, snap, process, units, values, cycles_at)
            architecture = reader.maybe("model.architecture", ArchitectureModel)
            if architecture is not None:
                styles.append(style_snapshot(snap, architecture))

        # cycles over time: HEAD cycles, matched in every snapshot by member overlap [CA]
        head = snapshots.head
        head_cycles = cycles_at.get(head.sha) or ()
        for members in sorted(head_cycles, key=lambda m: (-len(m), m))[: params.max_cycles]:
            entity = "cycle:" + ",".join(members)
            for snap in usable:
                at = cycles_at.get(snap.sha)
                matched = match_cycle(members, at) if at is not None else None
                values[("cycle_size", entity, None)][snap.sha] = (
                    None if at is None else float(len(matched)) if matched else 0.0
                )

        dates = {s.sha: s.date for s in usable}

        def build(key: SeriesKey) -> TimelineSeries:
            metric, entity, normalization = key
            points = tuple(
                SeriesPoint(snapshot_sha=s.sha, date=dates[s.sha], value=values[key].get(s.sha))
                for s in usable
            )
            return TimelineSeries(
                metric_id=metric, entity_id=entity, normalization=normalization, points=points
            )

        repo_keys = sorted(k for k in values if not k[1].startswith("module:"))
        module_keys = sorted((k for k in values if k[1].startswith("module:")), key=lambda k: (k[1], k[0]))
        events = [
            EventMarker(date=s.date, kind="tag", label=s.label or s.sha[:12])
            for s in snapshots.snapshots
            if "tag" in s.markers
        ]
        events.append(
            EventMarker(
                date=cutoff_datetime(snapshots.cutoff_date),
                kind="cutoff",
                label=cutoff_label(snapshots.cutoff_date),
            )
        )
        events.sort(key=lambda e: (e.date, e.kind, e.label))
        series_set = TimelineSeriesSet(
            series=tuple(build(k) for k in repo_keys),
            events=tuple(events),
            module_series=tuple(build(k) for k in module_keys),
            styles=tuple(styles),
        )
        return StepResult(artifacts={"timeline.series": series_set})

    def _collect(
        self,
        reader: ArtifactReader,
        snap: SnapshotRef,
        process: ProcessMetrics | None,
        units: dict[str, str | None],
        values: dict[SeriesKey, dict[str, float | None]],
        cycles_at: dict[str, tuple[tuple[str, ...], ...] | None],
    ) -> None:
        sha = snap.sha
        loc = reader.maybe("metrics.loc", LocTable)
        kloc: float | None = None
        if loc is not None:
            code = sum(e.code for e in loc.files)
            values[("loc_code", REPO, None)][sha] = float(code)
            kloc = code / 1000 if code else None
            partition = reader.maybe("model.modules", ModulePartition)
            if partition is not None:
                per_module: dict[str, int] = defaultdict(int)
                for entry in loc.files:
                    module = partition.assignment.get(file_id(entry.path))
                    if module is not None:
                        per_module[module] += entry.code
                for module, lines in per_module.items():
                    values[("loc_code", module, None)][sha] = float(lines)

        def put(metric: str, entity: str, value: float | None, normalize: bool = False) -> None:
            values[(metric, entity, None)][sha] = None if value is None else r6(value)
            if normalize:
                normalized = None if value is None or kloc is None else r6(value / kloc)
                values[(f"{metric}:{PER_KLOC}", entity, PER_KLOC)][sha] = normalized

        scores = reader.maybe("scores", ScoreSet)
        if scores is not None:
            put("score:overall", REPO, scores.overall.score)
            for dim in scores.dimensions:
                put(f"score:{dim.dimension.value}", REPO, dim.score)

        structure = reader.maybe("structure.summary", StructureSummary)
        if structure is not None:
            for name, (_direction, normalize) in STRUCTURE_FIELDS.items():
                raw = getattr(structure, name)
                put(f"structure.{name}", REPO, None if raw is None else float(raw), normalize)
            cycles_at[sha] = tuple(c.members for c in structure.cycles if c.level == "module")
        else:
            cycles_at[sha] = None

        for name, value in process_month(process, snap.date).items():
            put(f"process.{name}", REPO, value)

        for key in reader.keys("metrics/*"):
            if not snapshot_step(key):
                continue
            table = reader.get(key, MetricTable)
            for row in table.rows:
                if row.entity_id == REPO:
                    put(row.metric_id, REPO, row.value, units.get(row.metric_id) in COUNT_UNITS)
                elif row.entity_id.startswith("module:"):
                    put(row.metric_id, row.entity_id, row.value)

        finding_keys = [k for k in reader.keys("findings/*") if snapshot_step(k)]
        if finding_keys:
            count = sum(len(reader.get(k, FindingList).findings) for k in finding_keys)
            values[(f"findings:{PER_KLOC}", REPO, PER_KLOC)][sha] = r6(count / kloc) if kloc else None
