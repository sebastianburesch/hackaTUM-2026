"""Measure candidates per finding and the effort heuristic (BE-22).

Mapping rule → measure type (Abschnitt 26 table); rules without a modelled transformation get no measure (their
findings still receive effort and priority). The effort is a documented project heuristic
(``heuristic:be-22``, ``rules/grading/simulation.yaml``):

    effort_points = base(type) + LOC / loc_per_point + files · w_files + fan_in · w_fan_in + refs · w_refs

with S below ``effort_s_max`` and M below ``effort_m_max``, otherwise L.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from app.domain.algorithms.fas import minimum_feedback_arc_set
from app.domain.ids import edge_id
from app.domain.models.common import Effort
from app.domain.models.findings import Finding
from app.domain.models.graph import EdgeKind
from app.domain.models.measures import Measure, MeasureAction, MeasureType
from app.domain.simulation.model import CCN_BUCKET_LOWER, SimContext

RULE_MEASURES: Mapping[str, tuple[MeasureType, ...]] = {
    "ARCH-001": (MeasureType.BREAK_CYCLE,),
    "ARCH-002": (MeasureType.BREAK_CYCLE,),
    "ARCH-003": (MeasureType.FIX_VIOLATION,),
    "ARCH-004": (MeasureType.FIX_VIOLATION,),
    "ARCH-009": (MeasureType.FIX_VIOLATION,),
    "ARCH-007": (MeasureType.ROUTE_VIA_API,),
    "DES-001": (MeasureType.SPLIT_CLASS,),
    "DES-002": (MeasureType.SPLIT_CLASS,),
    "DES-003": (MeasureType.SPLIT_CLASS,),
    "EVO-001": (MeasureType.SPLIT_CLASS, MeasureType.ADD_TESTS),
    "CPX-001": (MeasureType.REDUCE_COMPLEXITY,),
    "CPX-002": (MeasureType.REDUCE_COMPLEXITY,),
    "CPX-003": (MeasureType.REDUCE_COMPLEXITY,),
    "DUP-001": (MeasureType.REMOVE_DUPLICATION,),
    "SEC-001": (MeasureType.UPGRADE_DEPENDENCY,),
    "SEC-002": (MeasureType.UPGRADE_DEPENDENCY,),
    "SEC-003": (MeasureType.REMOVE_SECRET,),
    "KNO-001": (MeasureType.SHARE_KNOWLEDGE,),
    "KNO-002": (MeasureType.SHARE_KNOWLEDGE,),
    "TST-001": (MeasureType.ADD_TESTS,),
    "TST-003": (MeasureType.ADD_TESTS,),
    "EVO-004": (MeasureType.ADD_TESTS,),
}

LITERATURE: Mapping[MeasureType, tuple[str, ...]] = {
    MeasureType.BREAK_CYCLE: ("martin2002", "eades1993"),
    MeasureType.SPLIT_CLASS: ("fowler1999",),
    MeasureType.REDUCE_COMPLEXITY: ("fowler1999",),
    MeasureType.REMOVE_DUPLICATION: ("fowler1999",),
}


@dataclass(frozen=True)
class EffortConfig:
    loc_per_point: float = 150.0
    w_files: float = 0.5
    w_fan_in: float = 0.2
    w_refs: float = 0.5
    s_max: float = 2.0
    m_max: float = 6.0
    base: Mapping[MeasureType, float] = field(
        default_factory=lambda: {
            MeasureType.UPGRADE_DEPENDENCY: 1.0,
            MeasureType.REMOVE_SECRET: 2.0,
            MeasureType.SHARE_KNOWLEDGE: 2.0,
            MeasureType.SPLIT_CLASS: 1.0,
        }
    )

    def effort(self, points: float) -> Effort:
        return Effort.S if points < self.s_max else Effort.M if points < self.m_max else Effort.L


@dataclass(frozen=True)
class EffortInput:
    loc: int = 0
    files: int = 0
    fan_in: int = 0
    refs: int = 0


def effort_points(cfg: EffortConfig, measure_type: MeasureType | None, size: EffortInput) -> float:
    base = cfg.base.get(measure_type, 0.0) if measure_type is not None else 0.0
    points = (
        base
        + size.loc / cfg.loc_per_point
        + size.files * cfg.w_files
        + size.fan_in * cfg.w_fan_in
        + size.refs * cfg.w_refs
    )
    return round(points, 2)


@dataclass(frozen=True)
class Texts:
    """Localized title/rationale/assumption per measure type (rendered by the step)."""

    title: Callable[[MeasureType, str], str]
    rationale: Callable[[MeasureType, Finding], str]
    assumptions: Callable[[MeasureType], tuple[str, ...]]


# ----------------------------------------------------------------------------------------------- helpers


def finding_files(ctx: SimContext, finding: Finding) -> tuple[str, ...]:
    """Production files a finding touches: files directly, module members, the file of a symbol."""
    files: set[str] = set()
    for entity in finding.entity_ids:
        if entity.startswith("file:"):
            files.add(entity)
        elif entity.startswith("module:"):
            files.update(ctx.module_files.get(entity, ()))
        elif entity in ctx.entity_file:
            files.add(ctx.entity_file[entity])
    if not files and finding.primary_span is not None:
        files.add(f"file:{finding.primary_span.path}")
    return tuple(sorted(files))


def finding_size(ctx: SimContext, finding: Finding) -> EffortInput:
    files = finding_files(ctx, finding)
    return EffortInput(
        loc=sum(ctx.file_loc.get(f, 0) for f in files),
        files=len(files),
        fan_in=sum(ctx.fan_in.get(f, 0) for f in files),
        refs=max(len(finding.edge_ids), len(finding.occurrences)),
    )


def _fact(finding: Finding, *needles: str) -> float | None:
    for fact in finding.facts:
        if any(n in fact.metric_id for n in needles) and isinstance(fact.value, int | float):
            return float(fact.value)
    return None


def _span_lines(finding: Finding) -> int:
    span = finding.primary_span
    return span.end_line - span.start_line + 1 if span is not None else 0


def _file_edge(ctx: SimContext, a: int, b: int, kind: str) -> MeasureAction:
    pa, pb = ctx.paths[a], ctx.paths[b]
    return MeasureAction(
        kind="invert_edge" if kind == "invert" else "cut_edge",
        entity_ids=(f"file:{pa}", f"file:{pb}"),
        edge_ids=(edge_id(EdgeKind.IMPORTS.value, f"file:{pa}", f"file:{pb}"),),
        label=f"{pa.rsplit('/', 1)[-1]} → {pb.rsplit('/', 1)[-1]}",
    )


def _cycle_actions(ctx: SimContext, finding: Finding) -> tuple[tuple[MeasureAction, ...], EffortInput]:
    """Weighted minimum FAS of the cycle's members (module level for module cycles, file level for file cycles);
    every cut arc is inverted via Dependency Inversion (cost = number of import sites)."""
    graph = ctx.graph
    if graph is None:
        return (), EffortInput()
    modules = {e for e in finding.entity_ids if e.startswith("module:")}
    files = {e for e in finding.entity_ids if e.startswith("file:")}
    weight = {(a, b): w for a, b, w in graph.edges if a != b}
    node_of: Callable[[int], str]
    if modules:
        members = modules
        node_of = lambda i: ctx.modules[graph.module_of[i]]  # noqa: E731
    elif files:
        members = files
        node_of = lambda i: f"file:{ctx.paths[i]}"  # noqa: E731
    else:
        return (), EffortInput()
    realizing: dict[tuple[str, str], list[tuple[int, int, float]]] = {}
    for (a, b), w in sorted(weight.items()):
        na, nb = node_of(a), node_of(b)
        if na != nb and na in members and nb in members:
            realizing.setdefault((na, nb), []).append((a, b, w))
    edges = [(s, t, sum(w for *_, w in v)) for (s, t), v in sorted(realizing.items())]
    cut = minimum_feedback_arc_set(members, edges)
    actions: list[MeasureAction] = []
    touched: set[str] = set()
    refs = 0
    for arc in cut:
        for a, b, w in realizing.get(arc, []):
            actions.append(_file_edge(ctx, a, b, "invert"))
            touched.add(f"file:{ctx.paths[a]}")
            refs += max(1, round(w))
    size = EffortInput(
        loc=sum(ctx.file_loc.get(f, 0) for f in touched),
        files=len(touched),
        fan_in=sum(ctx.fan_in.get(f, 0) for f in touched),
        refs=refs,
    )
    return tuple(actions), size


def _class_of(
    ctx: SimContext, finding: Finding, classes: Mapping[str, tuple[tuple[str, ...], ...]]
) -> str | None:
    for entity in finding.entity_ids:
        if entity in classes:
            return entity
    file_ids = set(finding_files(ctx, finding))
    candidates = sorted(
        c for c, f in ctx.entity_file.items() if f in file_ids and len(classes.get(c, ())) > 1
    )
    return candidates[0] if candidates else None


# ----------------------------------------------------------------------------------------------- builders


@dataclass(frozen=True)
class MeasureInputs:
    """Analysis facts used only to *propose* measures (the effect comes from ``SimContext``/``derive``)."""

    class_components: Mapping[str, tuple[tuple[str, ...], ...]] = field(default_factory=dict)
    """Class ID → LCOM4 method groups (design.classes)."""
    untested_hotspots: frozenset[str] = frozenset()
    """``file:<path>`` of hotspots without a test reference."""


def _actions(
    mtype: MeasureType, ctx: SimContext, finding: Finding, extra: MeasureInputs
) -> tuple[tuple[MeasureAction, ...], EffortInput] | None:
    size = finding_size(ctx, finding)
    if mtype is MeasureType.BREAK_CYCLE:
        actions, cut_size = _cycle_actions(ctx, finding)
        if not actions:
            fallback = finding.fix.actions if finding.fix else ()
            actions = tuple(a for a in fallback if a.kind in ("cut_edge", "invert_edge"))
            cut_size = size
        return (actions, cut_size) if actions else None
    if mtype in (MeasureType.FIX_VIOLATION, MeasureType.ROUTE_VIA_API):
        count = _fact(finding, "violation", "direct_access", "bypass")
        n = max(1, int(count) if count is not None else len(finding.edge_ids))
        action = MeasureAction(
            kind="reroute_edge",
            entity_ids=finding.entity_ids,
            edge_ids=finding.edge_ids,
            params={"violations": n},
        )
        return (action,), EffortInput(size.loc, size.files, size.fan_in, max(n, size.refs))
    if mtype is MeasureType.SPLIT_CLASS:
        cls = _class_of(ctx, finding, extra.class_components)
        groups = extra.class_components.get(cls, ()) if cls else ()
        if finding.fix is not None:
            for fix_action in finding.fix.actions:
                if fix_action.kind == "split_class" and fix_action.groups:
                    cls, groups = fix_action.entity_ids[0], fix_action.groups
        if cls is None or len(groups) < 2:
            return None
        return (MeasureAction.split_class(cls, groups, label=" / ".join(g[0] for g in groups if g)),), size
    if mtype is MeasureType.REDUCE_COMPLEXITY:
        loc = _fact(finding, "nloc", "loc", "length", "lines")
        ccn = _fact(finding, "ccn", "cyclomatic")
        lines = int(loc) if loc is not None else _span_lines(finding)
        if lines <= 0:
            return None
        bucket = sum(1 for lower in CCN_BUCKET_LOWER if ccn is not None and ccn >= lower) - 1
        action = MeasureAction(
            kind="extract_function",
            entity_ids=(finding.entity_ids[0],),
            params={"loc": lines, "bucket": max(bucket, 0) if ccn is not None else 2},
        )
        return (action,), EffortInput(lines, 1, size.fan_in, 1)
    if mtype is MeasureType.REMOVE_DUPLICATION:
        spans = {(s.path, s.start_line) for s in finding.all_spans}
        clone_key: str | None = None
        lines, instances = 0, 0
        for cid, clone in sorted(ctx.clones.items()):
            if spans & {(s.path, s.start_line) for s in clone.instances}:
                clone_key, lines, instances = cid, clone.lines, len(clone.instances)
                break
        if clone_key is None:
            lines = int(_fact(finding, "lines", "loc") or _span_lines(finding))
            instances = max(2, len({s.path for s in finding.all_spans}))
            clone_key = f"{lines}:{instances}:{finding.fingerprint}"
        if lines <= 0:
            return None
        action = MeasureAction(
            kind="remove_clone", entity_ids=finding.entity_ids, params={"clone": clone_key}
        )
        return (action,), EffortInput(lines * instances, instances, size.fan_in, instances)
    if mtype is MeasureType.UPGRADE_DEPENDENCY:
        return _upgrade(ctx, finding, size)
    if mtype is MeasureType.REMOVE_SECRET:
        return (MeasureAction(kind="remove_secret", entity_ids=finding.entity_ids),), size
    if mtype is MeasureType.SHARE_KNOWLEDGE:
        modules = sorted(
            {e for e in finding.entity_ids if e.startswith("module:")}
            | {ctx.file_module[f] for f in finding_files(ctx, finding) if f in ctx.file_module}
        )
        if not modules:
            return None
        return (MeasureAction(kind="add_owner", entity_ids=tuple(modules)),), size
    if mtype is MeasureType.ADD_TESTS:
        files = tuple(f for f in finding_files(ctx, finding) if f not in ctx.test_files)
        if finding.rule_id == "EVO-001":
            files = tuple(f for f in files if f in extra.untested_hotspots)
        if not files:
            return None
        return (MeasureAction(kind="add_test", entity_ids=files),), EffortInput(
            sum(ctx.file_loc.get(f, 0) for f in files) // 2, len(files), 0, 0
        )
    return None  # pragma: no cover - MeasureType is closed


def _version_key(version: str) -> tuple[tuple[int, int | str], ...]:
    parts: list[tuple[int, int | str]] = []
    for token in version.replace("-", ".").split("."):
        parts.append((0, int(token)) if token.isdigit() else (1, token))
    return tuple(parts)


def upgrade_target(versions: Sequence[Sequence[str]], current: str | None) -> str | None:
    """Smallest version that fixes every given vulnerability (max of the per-vulnerability minimum fixed
    versions); ``None`` if one of them has no fix or the target equals an affected version."""
    targets: list[str] = []
    for fixed in versions:
        if not fixed:
            return None
        targets.append(min(fixed, key=_version_key))
    if not targets:
        return None
    target = max(targets, key=_version_key)
    if current is not None and _version_key(target) <= _version_key(current):
        return None
    return target


def _upgrade(
    ctx: SimContext, finding: Finding, size: EffortInput
) -> tuple[tuple[MeasureAction, ...], EffortInput] | None:
    deps = {e.removeprefix("dep:") for e in finding.entity_ids if e.startswith("dep:")}
    vulns = [v for v in ctx.vulnerabilities if f"{v.ecosystem}:{v.package}" in deps]
    if not vulns:
        return None
    by_pkg: dict[tuple[str, str], list[str]] = {}
    actions: list[MeasureAction] = []
    for v in vulns:
        by_pkg.setdefault((v.ecosystem, v.package), []).append(v.osv_id)
    for (eco, pkg), osv_ids in sorted(by_pkg.items()):
        pkg_vulns = [v for v in vulns if (v.ecosystem, v.package) == (eco, pkg)]
        current = pkg_vulns[0].version
        target = upgrade_target([v.fixed_versions for v in pkg_vulns], current)
        if target is None:
            continue
        # OSV check against the data snapshot: the target must not itself be a known affected version.
        clean = all(
            v.version != target for v in ctx.vulnerabilities if (v.ecosystem, v.package) == (eco, pkg)
        )
        if not clean:
            continue
        actions.append(
            MeasureAction(
                kind="upgrade_dependency",
                entity_ids=(f"dep:{eco}:{pkg}",),
                params={"osv_ids": ",".join(sorted(osv_ids)), "target_version": target, "verified": True},
                label=f"{pkg} → {target}",
            )
        )
    if not actions:
        return None
    importers = {s.path for v in vulns for s in v.importers}
    return tuple(actions), EffortInput(0, len(importers), 0, len(importers))


@dataclass(frozen=True)
class Proposal:
    measure: Measure
    effort_points: float


def propose(
    ctx: SimContext, findings: Sequence[Finding], extra: MeasureInputs, cfg: EffortConfig, texts: Texts
) -> list[Proposal]:
    """Measure candidates (without impact/priority yet), deterministic order: findings by fingerprint."""
    result: list[Proposal] = []
    for finding in sorted(findings, key=lambda f: f.fingerprint):
        for mtype in RULE_MEASURES.get(finding.rule_id, ()):
            built = _actions(mtype, ctx, finding, extra)
            if built is None:
                continue
            actions, size = built
            points = effort_points(cfg, mtype, size)
            subject = finding.title
            result.append(
                Proposal(
                    Measure(
                        id=f"m-{mtype.value}-{finding.fingerprint}",
                        type=mtype,
                        title=texts.title(mtype, subject),
                        finding_fingerprints=(finding.fingerprint,),
                        actions=actions,
                        expected_impact=(),
                        effort=cfg.effort(points),
                        rationale=texts.rationale(mtype, finding),
                        assumptions=texts.assumptions(mtype),
                        literature=LITERATURE.get(mtype, ()),
                    ),
                    points,
                )
            )
    return result
