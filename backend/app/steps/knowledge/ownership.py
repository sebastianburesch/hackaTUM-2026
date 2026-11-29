"""``model.ownership`` and ``analyze.ownership`` (BE-15).

Degree of Authorship (Fritz et al. 2014) as used by Avelino et al. 2016 for the truck factor:
``DOA = 3.293 + 1.098·FA + 0.164·DL − 0.321·ln(1 + AC)``; a developer is an *author* of a file when the
normalized DOA is > 0.75 and the absolute DOA is ≥ 3.293. [VERIFIZIEREN] Coefficients and thresholds match the
values published in Avelino et al. 2016 ("A novel approach for estimating truck factors", ICPC 2016, Sec. 3); they
live in ``app.domain.algorithms.ownership``. DL counts every change of the developer including the creating commit
(FA = 1 for the first relevant committer), AC every change by somebody else.
"""

from collections import Counter
from datetime import datetime, timedelta
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.ownership import degree_of_authorship, doa_authors, truck_factor
from app.domain.ids import file_id, path_of
from app.domain.models.analysis import HotspotTable, KnowledgeSummary, ModuleKnowledge
from app.domain.models.common import CodeSpan
from app.domain.models.graph import ModulePartition
from app.domain.models.history import (
    AuthorTable,
    CommitLog,
    FileAuthorship,
    FileOwnership,
    OwnershipTable,
)
from app.domain.models.inventory import FileClass, FileInventory
from app.domain.models.metrics import MetricTable
from app.domain.models.parse import LocTable
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.knowledge._common import (
    REPO,
    change_counts,
    fact,
    line_counts,
    metric_table,
    module_lookup,
    path_span,
    pct,
    r6,
    reduced,
    relevant_commits,
    rename_map,
    short_name,
)

_NOT_KNOWLEDGE = frozenset({FileClass.GENERATED, FileClass.VENDORED, FileClass.BINARY})
"""Files nobody needs to know: generated, vendored and binary files do not count for the truck factor."""


class OwnershipModelParams(StepParams):
    exclude_bots: bool = True


def bot_ids(authors: AuthorTable | None) -> frozenset[str]:
    return frozenset(a.id for a in authors.authors if a.is_bot) if authors is not None else frozenset()


def ownership_table(
    log: CommitLog, exclude_bots: bool, end: datetime, bots: frozenset[str]
) -> OwnershipTable:
    counts = change_counts(relevant_commits(log, exclude_bots, end, None, bots), rename_map(log))
    files: list[FileOwnership] = []
    for path in sorted(counts.changes):
        changes = counts.changes[path]
        total = sum(changes.values())
        doas = {
            a: degree_of_authorship(counts.first_author[path] == a, n, total - n) for a, n in changes.items()
        }
        top = max(doas.values())
        authors = set(doa_authors(doas))
        files.append(
            FileOwnership(
                file_id=file_id(path),
                authors=tuple(
                    FileAuthorship(
                        author_id=a,
                        doa_absolute=r6(doas[a]),
                        doa_normalized=r6(min(1.0, max(0.0, doas[a] / top))) if top > 0 else 0.0,
                        is_author=a in authors,
                        share=r6(changes[a] / total),
                    )
                    for a in sorted(doas, key=lambda a: (-doas[a], a))
                ),
            )
        )
    return OwnershipTable(files=tuple(files), last_activity=dict(sorted(counts.last_activity.items())))


@register_step
class OwnershipModelStep(PipelineStep):
    """DOA per file and author over the whole relevant history, plus the last activity per author."""

    id: ClassVar[str] = "model.ownership"
    module_id: ClassVar[str] = "be-15"
    stage = Stage.MODEL
    scope = Scope.HISTORY
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits",)
    optional_requires: ClassVar[tuple[str, ...]] = ("history.authors",)
    provides: ClassVar[tuple[str, ...]] = ("history.ownership",)
    Params: ClassVar[type[StepParams]] = OwnershipModelParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, OwnershipModelParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        bots = bot_ids(ctx.inputs.maybe("history.authors", AuthorTable))
        table = ownership_table(log, params.exclude_bots, ctx.clock.now(), bots)
        return StepResult(artifacts={"history.ownership": table})


class OwnershipParams(StepParams):
    inactive_days: int = Field(default=180, ge=1)
    """Knowledge loss: all DOA authors inactive for more than 180 days before the HEAD date."""
    truck_factor_coverage: float = Field(default=0.5, gt=0.0, lt=1.0)
    """Avelino et al. 2016: authors are removed until more than 50 % of the files are orphaned."""
    minor_share: float = Field(default=0.05, gt=0.0, lt=1.0)
    """Minor contributor: less than 5 % of a file's changes (Bird et al. 2011)."""
    island_share: float = Field(default=0.8, gt=0.0, le=1.0)
    """[POC: ``knowledge-island``] hotspot whose main author made more than 80 % of the changes."""
    min_module_files: int = Field(default=2, ge=1)
    """KNO-002 only for modules with at least this many files (a single file always has one author)."""
    max_findings: int = Field(default=5, ge=0)


def _current_files(inventory: FileInventory | None) -> set[str] | None:
    if inventory is None:
        return None
    return {file_id(f.path) for f in inventory.files if f.file_class not in _NOT_KNOWLEDGE}


@register_step
class OwnershipStep(PipelineStep):
    """Truck factor, knowledge loss, knowledge concentration per module, orphaned hotspots (KNO-001), modules
    that depend on one person (KNO-002, with knowledge islands as facts)."""

    id: ClassVar[str] = "analyze.ownership"
    module_id: ClassVar[str] = "be-15"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.ownership",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "model.modules",
        "evolution.hotspots",
        "history.authors",
        "inventory.files",
        "metrics.loc",
        "metrics/analyze.conway",
    )
    provides: ClassVar[tuple[str, ...]] = (
        "knowledge.summary",
        "metrics/analyze.ownership",
        "findings/analyze.ownership",
    )
    Params: ClassVar[type[StepParams]] = OwnershipParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, OwnershipParams)
        table = ctx.inputs.get("history.ownership", OwnershipTable)
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        hotspots = ctx.inputs.maybe("evolution.hotspots", HotspotTable)
        bots = bot_ids(ctx.inputs.maybe("history.authors", AuthorTable))
        current = _current_files(ctx.inputs.maybe("inventory.files", FileInventory))
        lengths = line_counts(ctx.inputs.maybe("metrics.loc", LocTable))
        module_of = module_lookup(partition)
        now = ctx.clock.now()
        limit = timedelta(days=params.inactive_days)

        def inactive(author: str) -> bool:
            last = table.last_activity.get(author)
            return last is None or now - last > limit

        owned = {
            f.file_id: f
            for f in table.files
            if (current is None or f.file_id in current) and any(a.author_id not in bots for a in f.authors)
        }
        file_authors = {
            fid: frozenset(a.author_id for a in f.authors if a.is_author and a.author_id not in bots)
            for fid, f in owned.items()
        }
        lost = {fid for fid, authors in file_authors.items() if authors and all(inactive(a) for a in authors)}
        tf = truck_factor(file_authors, params.truck_factor_coverage)
        total = len(file_authors)
        loss_share = r6(len(lost) / total) if total else None

        def span_of(fid: str) -> tuple[CodeSpan, ...]:
            path = path_of(fid) or fid
            return (path_span(ctx, path, lengths.get(path)),)

        # --- modules ------------------------------------------------------------------------------------
        by_module: dict[str, list[str]] = {}
        for fid in sorted(file_authors):
            module = module_of(fid)
            if module is not None:
                by_module.setdefault(module, []).append(fid)
        module_rows: list[ModuleKnowledge] = []
        module_tf: dict[str, tuple[int, tuple[str, ...], float]] = {}
        for module, fids in sorted(by_module.items()):
            authors_of = {fid: file_authors[fid] for fid in fids}
            m_tf = truck_factor(authors_of, params.truck_factor_coverage)
            per_author: Counter[str] = Counter(a for authors in authors_of.values() for a in authors)
            top_share = r6(max(per_author.values()) / len(fids)) if per_author else None
            module_tf[module] = (m_tf.value, m_tf.removed, m_tf.orphaned_share)
            module_rows.append(
                ModuleKnowledge(
                    module_id=module,
                    truck_factor=m_tf.value,
                    authors=len(per_author),
                    top_author_share=top_share,
                    knowledge_loss_share=r6(sum(fid in lost for fid in fids) / len(fids)),
                )
            )

        # --- hotspots: orphaned (KNO-001) and knowledge islands ----------------------------------------
        candidates = [h for h in hotspots.hotspots if h.is_candidate] if hotspots is not None else []
        orphaned = [h for h in candidates if h.file_id in lost]
        islands: list[tuple[str, float, float]] = []
        for h in candidates:
            ownership = owned.get(h.file_id)
            if ownership is None:
                continue
            humans = [a for a in ownership.authors if a.author_id not in bots]
            main = max(humans, key=lambda a: (a.share, a.author_id)) if humans else None
            if main is not None and main.share > params.island_share:
                islands.append((h.file_id, main.share, h.hotspot_score))

        rows: list[tuple[str, str, float | None]] = [
            ("truck_factor", REPO, float(tf.value) if total else None),
            ("knowledge_loss_share", REPO, loss_share),
            ("orphaned_hotspots", REPO, float(len(orphaned)) if hotspots is not None else None),
            ("knowledge_islands", REPO, float(len(islands)) if hotspots is not None else None),
        ]
        for m in module_rows:
            rows += [
                ("truck_factor", m.module_id, float(m.truck_factor) if m.truck_factor is not None else None),
                ("knowledge_loss_share", m.module_id, m.knowledge_loss_share),
                ("module_authors", m.module_id, float(m.authors)),
                ("top_author_share", m.module_id, m.top_author_share),
            ]
        for fid, f in owned.items():
            minor = sum(1 for a in f.authors if a.author_id not in bots and a.share < params.minor_share)
            if minor:
                rows.append(("minor_contributors", fid, float(minor)))
        for fid, share, _score in islands:
            rows.append(("knowledge_island_share", fid, share))

        # --- findings -----------------------------------------------------------------------------------
        fb = ctx.findings.for_step(self)
        for h in orphaned[: params.max_findings]:
            path = path_of(h.file_id) or h.file_id
            spans = span_of(h.file_id)
            authors = file_authors[h.file_id]
            last = max((table.last_activity[a] for a in authors if a in table.last_activity), default=None)
            days = (now - last).days if last is not None else None
            facts = (
                fact(
                    self,
                    "knowledge_loss_share",
                    h.file_id,
                    1.0,
                    f"All {len(authors)} knowledge holders inactive for more than {params.inactive_days} days",
                    unit="ratio",
                    spans=spans,
                ),
                fact(
                    self,
                    "hotspot_score",
                    h.file_id,
                    h.hotspot_score,
                    f"Hotspot rank {h.rank}, {h.revisions} changes in the window",
                    unit="ratio",
                    spans=spans,
                ),
            )
            fb.add(
                rule_id="KNO-001",
                entities=(h.file_id,),
                facts=facts,
                template_vars={
                    "name": short_name(path),
                    "path": path,
                    "authors": len(authors),
                    "days": days,
                    "inactive_days": params.inactive_days,
                    "revisions": h.revisions,
                    "rank": h.rank,
                },
                primary_span=spans[0],
            )

        active_authors = {a for a in table.last_activity if a not in bots and not inactive(a)}
        single = [
            m
            for m in module_rows
            if m.truck_factor == 1 and len(by_module[m.module_id]) >= params.min_module_files
        ]
        # A repository with at most one active person is a repo-level fact (truck factor), not one per module.
        if len(active_authors) >= 2:
            single.sort(key=lambda m: (-len(by_module[m.module_id]), m.module_id))
            names = {m.id: m.name for m in partition.modules} if partition is not None else {}
            for m in single[: params.max_findings]:
                fids = by_module[m.module_id]
                key_person = module_tf[m.module_id][1][0]
                owned_by_key = [fid for fid in fids if key_person in file_authors[fid]]
                spans = tuple(s for fid in owned_by_key[:5] for s in span_of(fid))
                orphaned_share = module_tf[m.module_id][2]
                module_islands = [i for i in islands if module_of(i[0]) == m.module_id]
                module_facts = [
                    fact(
                        self,
                        "truck_factor",
                        m.module_id,
                        1,
                        f"Without one person, {pct(orphaned_share)} of the {len(fids)} files would have no knowledge holder",
                        unit="authors",
                        spans=spans,
                    ),
                ]
                module_facts += [
                    fact(
                        self,
                        "knowledge_island_share",
                        fid,
                        share,
                        f"Knowledge island: {pct(share)} of the changes to {short_name(path_of(fid) or fid)} by "
                        "one person",
                        unit="ratio",
                        spans=span_of(fid),
                    )
                    for fid, share, _score in module_islands
                ]
                fb.add(
                    rule_id="KNO-002",
                    entities=(m.module_id,),
                    facts=module_facts,
                    template_vars={
                        "name": names.get(m.module_id, m.module_id.removeprefix("module:")),
                        "files": len(fids),
                        "orphaned": orphaned_share,
                        "inactive": inactive(key_person),
                        "inactive_days": params.inactive_days,
                        "islands": len(module_islands),
                    },
                    primary_span=spans[0],
                )

        conway = ctx.inputs.maybe("metrics/analyze.conway", MetricTable)
        value = conway.repo_value("socio_technical_congruence") if conway is not None else None
        congruence = r6(min(1.0, max(0.0, value))) if value is not None else None
        summary = KnowledgeSummary(
            truck_factor=tf.value if total else None,
            knowledge_loss_share=loss_share,
            congruence=congruence,
            modules=tuple(module_rows),
            inactive_days_threshold=params.inactive_days,
        )
        notes = []
        if partition is None:
            notes.append("no module partition (model.modules): no module values, no KNO-002")
        if hotspots is None:
            notes.append("no hotspots (evolution.hotspots): no KNO-001, no knowledge islands")
        return StepResult(
            artifacts={"knowledge.summary": summary},
            findings=fb.build(),
            metrics=metric_table(self.id, rows),
            coverage=reduced(self, "; ".join(notes)) if notes else None,
        )
