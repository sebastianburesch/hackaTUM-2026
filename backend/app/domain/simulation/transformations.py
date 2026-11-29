"""Transformations of the analysis model, one per ``MeasureType`` (BE-22, Abschnitt 26).

A transformation is pure: ``(context, state, measure) → state``. It only records *what* changes (which edges are
cut, which clone disappears …); ``model.derive`` recomputes the metrics from that. Each measure type accepts only
its own action kinds – a mismatch is a programming error, never silently ignored.
"""

from collections.abc import Callable, Mapping
from dataclasses import replace

from app.domain.models.measures import ActionKind, Measure, MeasureAction, MeasureType
from app.domain.simulation.model import Arc, SimContext, SimState

Transformation = Callable[[SimContext, SimState, Measure], SimState]

ALLOWED: Mapping[MeasureType, frozenset[ActionKind]] = {
    MeasureType.BREAK_CYCLE: frozenset({"cut_edge", "invert_edge"}),
    MeasureType.FIX_VIOLATION: frozenset({"reroute_edge", "cut_edge", "invert_edge"}),
    MeasureType.ROUTE_VIA_API: frozenset({"reroute_edge"}),
    MeasureType.SPLIT_CLASS: frozenset({"split_class"}),
    MeasureType.REDUCE_COMPLEXITY: frozenset({"extract_function"}),
    MeasureType.REMOVE_DUPLICATION: frozenset({"remove_clone"}),
    MeasureType.UPGRADE_DEPENDENCY: frozenset({"upgrade_dependency"}),
    MeasureType.REMOVE_SECRET: frozenset({"remove_secret"}),
    MeasureType.SHARE_KNOWLEDGE: frozenset({"add_owner"}),
    MeasureType.ADD_TESTS: frozenset({"add_test"}),
}


def _arc(ctx: SimContext, action: MeasureAction) -> Arc | None:
    index = ctx.path_index
    if len(action.entity_ids) != 2:
        return None
    a, b = index.get(action.entity_ids[0]), index.get(action.entity_ids[1])
    return (a, b) if a is not None and b is not None else None


def _apply(ctx: SimContext, state: SimState, measure: Measure, action: MeasureAction) -> SimState:
    kind = action.kind
    if kind in ("cut_edge", "invert_edge"):
        arc = _arc(ctx, action)
        if arc is None:
            return state
        if kind == "cut_edge":
            return replace(state, removed=state.removed | {arc})
        return replace(state, inverted=state.inverted | {arc})
    if kind == "reroute_edge":
        return replace(
            state, fixed_violations=state.fixed_violations + int(action.params.get("violations", 1))
        )
    if kind == "split_class":
        return replace(state, split_classes=state.split_classes | set(action.entity_ids))
    if kind == "extract_function":
        entry = (action.entity_ids[0], int(action.params["loc"]), int(action.params["bucket"]))
        return replace(state, reduced=state.reduced | {entry})
    if kind == "remove_clone":
        return replace(state, removed_clones=state.removed_clones | {str(action.params["clone"])})
    if kind == "upgrade_dependency":
        ids = {i for i in str(action.params.get("osv_ids", "")).split(",") if i}
        return replace(state, upgraded=state.upgraded | ids)
    if kind == "remove_secret":
        return replace(state, removed_secrets=state.removed_secrets | set(measure.finding_fingerprints))
    if kind == "add_owner":
        return replace(state, shared_modules=state.shared_modules | set(action.entity_ids))
    if kind == "add_test":
        return replace(state, tested_files=state.tested_files | set(action.entity_ids))
    raise ValueError(f"unknown action kind {kind!r}")  # pragma: no cover - ActionKind is closed


def _transformation(measure_type: MeasureType) -> Transformation:
    allowed = ALLOWED[measure_type]

    def transform(ctx: SimContext, state: SimState, measure: Measure) -> SimState:
        if measure.type is not measure_type:
            raise ValueError(f"transformation {measure_type} cannot apply measure of type {measure.type}")
        for action in measure.actions:
            if action.kind not in allowed:
                raise ValueError(f"{measure_type}: action {action.kind!r} is not allowed")
            state = _apply(ctx, state, measure, action)
        return state

    return transform


TRANSFORMATIONS: Mapping[MeasureType, Transformation] = {t: _transformation(t) for t in MeasureType}
