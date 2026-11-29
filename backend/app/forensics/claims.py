"""Claim levels and ranking. Thresholds are project heuristics (methodology: "project heuristic"); the wording lives
in the frontend (``erosion.json``) and never states causation."""

from app.domain.models.forensics import ClaimLevel, ErosionCost, ErosionObject
from app.domain.models.origins import FindingOrigin

STRONG_MIN_FIXES = 10
MODERATE_MIN_FIXES = 5
ALPHA = 0.05
STRONG_MIN_RR_CONTROL = 1.5
ORDER: dict[ClaimLevel, int] = {"strong": 0, "moderate": 1, "descriptive": 2, "unknown": 3}


def level(birth: FindingOrigin | None, cost: ErosionCost | None) -> ClaimLevel:
    if birth is None or birth.status != "exact" or cost is None:
        return "unknown"
    before_ok = cost.q_before is not None and cost.q_before <= ALPHA
    control_ok = cost.q_control is not None and cost.q_control <= ALPHA
    if (
        birth.confidence == "high"
        and cost.boundary_fixes_after >= STRONG_MIN_FIXES
        and before_ok
        and control_ok
        and (cost.rr_control or 0) >= STRONG_MIN_RR_CONTROL
    ):
        return "strong"
    if cost.boundary_fixes_after >= MODERATE_MIN_FIXES and (before_ok or control_ok):
        return "moderate"
    return "descriptive"


def params(
    birth: FindingOrigin | None,
    since: FindingOrigin,
    cost: ErosionCost | None,
    anchor: tuple[str, int] | None,
) -> dict[str, str | int | float]:
    """Template variables; numbers rounded for display, dates as ISO days."""
    result: dict[str, str | int | float] = {}
    if birth is not None and birth.commit is not None:
        result["year"] = birth.commit.date.year
        result["date"] = birth.commit.date.date().isoformat()
    elif since.window is not None:
        result["date"] = since.window[1].date.date().isoformat()
    if anchor is not None:
        result["file"], result["line"] = anchor
    if cost is not None:
        result["n"] = cost.boundary_fixes_after
        result["fixes"] = cost.fixes_after
        if cost.rr_before is not None:
            result["rrBefore"] = round(cost.rr_before, 1)
        if cost.rr_control is not None:
            result["rrControl"] = round(cost.rr_control, 1)
    return result


def rank_key(obj: ErosionObject) -> tuple[int, int, float, str]:
    fixes = obj.cost.boundary_fixes_after if obj.cost else 0
    rr = obj.cost.rr_control if obj.cost and obj.cost.rr_control is not None else 0.0
    return (ORDER[obj.claim], -fixes, -rr, obj.fingerprint)


def headline(objects: list[ErosionObject]) -> str | None:
    for wanted in ("strong", "moderate"):
        match = next((o.fingerprint for o in objects if o.claim == wanted), None)
        if match is not None:
            return match
    return None
