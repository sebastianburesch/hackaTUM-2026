"""Erosion forensics (CCR-0142), built on the finding origins (CCR-0141).

For the erosion findings of a repository (cycles, layer violations, API bypasses) it answers: when did the erosion
first appear (even if it grew and its fingerprint changed since), how many bug fixes had to change code on both sides
of it since, and is that more than before and more than in comparable files. Temporal association only.

- ``objects`` – erosion rules, nodes, selection · ``sides`` – involved files per side
- ``lineage`` – predecessor lookup and growth steps · ``cost`` – bug fixes, exposure, rates
- ``control`` – hash-matched control files · ``claims`` – claim level, template parameters, ranking

Never invents a commit: the birth comes only from ``app.origins.trace``.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from app.domain.algorithms.stats import benjamini_hochberg, rate_test
from app.domain.models.findings import FindingList
from app.domain.models.forensics import BoundaryFix, ErosionCost, ErosionKind, ErosionObject
from app.domain.models.graph import CodeGraph, ModulePartition
from app.domain.models.history import CommitRecord
from app.domain.models.inventory import FileInventory
from app.domain.models.origins import FindingOrigin, OriginCommit
from app.forensics import claims
from app.forensics.control import control_sides
from app.forensics.cost import HistoryIndex, count, periods, rate
from app.forensics.lineage import growth, lineage_lookup
from app.forensics.objects import nodes_of
from app.forensics.sides import sides as sides_of
from app.origins import OriginContext, trace

MAX_FIXES_SHOWN = 100


@dataclass(frozen=True)
class ForensicsContext:
    origin: OriginContext
    """Trace inputs of the finding (``OriginService.context_for``)."""
    current_form: FindingOrigin
    """Birth certificate of the current shape (``OriginService.origin``, shared cache with the drawer)."""
    kind: ErosionKind
    findings_at: Callable[[str], FindingList | None]
    """Stored findings of the producing step per snapshot."""
    graph: CodeGraph | None
    partition: ModulePartition | None
    inventory: FileInventory | None
    index: HistoryIndex
    excluded: frozenset[str] = frozenset()
    """Files of all erosion objects (never control files)."""


@dataclass(frozen=True)
class Draft:
    obj: ErosionObject
    birth: FindingOrigin | None
    p_before: float | None
    p_control: float | None
    anchor: tuple[str, int] | None


def object_sides(ctx: ForensicsContext) -> tuple[tuple[str, ...], ...]:
    return sides_of(ctx.origin.finding, ctx.kind, ctx.graph, ctx.partition)


def draft(ctx: ForensicsContext) -> Draft:
    finding = ctx.origin.finding
    current = ctx.current_form
    lookup = lineage_lookup(finding, ctx.kind, ctx.findings_at)
    lineage: FindingOrigin | None = trace(replace(ctx.origin, finding_at=lookup))
    if lineage == current:
        lineage = None
    steps = growth(ctx.origin.snapshots, lookup, ctx.kind, ctx.origin.commits, ctx.origin.links)
    birth = lineage if lineage is not None and lineage.status == "exact" else current
    if birth.status != "exact" or birth.commit is None:
        birth_or_none: FindingOrigin | None = None
    else:
        birth_or_none = birth
    sides = object_sides(ctx)

    cost: ErosionCost | None = None
    fixes: tuple[BoundaryFix, ...] = ()
    p_before = p_control = None
    if birth_or_none is not None and birth_or_none.commit is not None and ctx.origin.snapshots:
        born = birth_or_none.commit.date
        (a_start, a_end), (b_start, b_end) = periods(born, ctx.origin.snapshots[-1].date)
        after = count(ctx.index, sides, a_start, a_end)
        before = count(ctx.index, sides, b_start, b_end, include_start=True)
        control = control_sides(finding.fingerprint, sides, ctx.excluded, ctx.inventory, ctx.index, born)
        controlled = count(ctx.index, control, a_start, a_end) if control else None
        rate_after = rate(after.boundary_fixes, after.exposure) or 0.0
        rate_before = rate(before.boundary_fixes, before.exposure)
        rate_control = rate(controlled.boundary_fixes, controlled.exposure) if controlled else None
        p_before = rate_test(after.boundary_fixes, after.exposure, before.boundary_fixes, before.exposure)
        if controlled is not None:
            p_control = rate_test(
                after.boundary_fixes, after.exposure, controlled.boundary_fixes, controlled.exposure
            )
        cost = ErosionCost(
            boundary_fixes_after=after.boundary_fixes,
            fixes_after=after.fixes,
            boundary_fixes_before=before.boundary_fixes,
            fixes_before=before.fixes,
            exposure_after=round(after.exposure, 2),
            exposure_before=round(before.exposure, 2),
            rate_after=round(rate_after, 3),
            rate_before=None if rate_before is None else round(rate_before, 3),
            rate_control=None if rate_control is None else round(rate_control, 3),
            rr_before=_ratio(rate_after, rate_before),
            rr_control=_ratio(rate_after, rate_control),
            boundary_share_after=round(after.boundary_touching / after.touching, 3)
            if after.touching
            else 0.0,
            control_files=sum(len(g) for g in control) if control else 0,
        )
        fixes = tuple(
            BoundaryFix(commit=_commit(ctx, record), boundary=crosses)
            for record, crosses in after.evidence[:MAX_FIXES_SHOWN]
        )

    span = finding.primary_span
    obj = ErosionObject(
        fingerprint=finding.fingerprint,
        rule_id=finding.rule_id,
        kind=ctx.kind,
        nodes=nodes_of(finding, ctx.kind),
        current_form=current,
        lineage=lineage,
        growth=steps,
        sides=sides,
        cost=cost,
        fixes=fixes,
        claim="unknown",
    )
    return Draft(obj, birth_or_none, p_before, p_control, (span.path, span.start_line) if span else None)


def finish(drafts: Sequence[Draft]) -> list[ErosionObject]:
    """Benjamini-Hochberg over all tests of the request, then claim level, parameters and ranking."""
    p_values: list[float | None] = []
    for d in drafts:
        p_values += [d.p_before, d.p_control]
    q_values = benjamini_hochberg(p_values)
    objects = []
    for i, d in enumerate(drafts):
        cost = d.obj.cost
        if cost is not None:
            q_before, q_control = q_values[2 * i], q_values[2 * i + 1]
            cost = cost.model_copy(
                update={
                    "q_before": None if q_before is None else round(q_before, 4),
                    "q_control": None if q_control is None else round(q_control, 4),
                }
            )
        level = claims.level(d.birth, cost)
        objects.append(
            d.obj.model_copy(
                update={
                    "cost": cost,
                    "claim": level,
                    "claim_params": claims.params(d.birth, d.obj.current_form, cost, d.anchor),
                }
            )
        )
    return sorted(objects, key=claims.rank_key)


def _ratio(numerator: float, denominator: float | None) -> float | None:
    if denominator is None or denominator <= 0:
        return None
    return round(numerator / denominator, 2)


def _commit(ctx: ForensicsContext, record: CommitRecord) -> OriginCommit:
    return OriginCommit(
        sha=record.sha,
        date=record.committer_date,
        author_id=record.author_id,
        subject=record.subject[:200],
        url=ctx.origin.links.commit_url(ctx.origin.repo, record.sha),
    )
