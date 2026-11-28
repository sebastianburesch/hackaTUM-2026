"""Finding matching between base and head (BE-26, Abschnitt 11.3/26).

1. same fingerprint → ``persisting`` (``changed`` if the severity changed);
2. structural findings of the base side are re-anchored with the rename map (``git diff -M``) and matched by the
   recomputed fingerprint (``domain.fingerprint``, never rebuilt by hand);
3. [CA: ``cyclePredecessor``] unmatched cycles (ARCH-001/002) are paired by member overlap: highest Jaccard
   similarity, then more common members, then base fingerprint. Same set → ``persisting``, overlap → ``changed``
   with the facts "hinzugekommene/entfallene Module" – otherwise a grown cycle would show as "resolved + new";
4. the rest is ``new`` (head) or ``resolved`` (base).
"""

from collections.abc import Mapping, Sequence

from app.domain.algorithms.stats import jaccard
from app.domain.fingerprint import fingerprint, structural_anchor
from app.domain.models.comparison import FindingDelta, FindingStatus
from app.domain.models.findings import Finding

CYCLE_RULES = frozenset({"ARCH-001", "ARCH-002"})


def translate(entity: str, renames: Mapping[str, str]) -> str:
    """``file:<old>`` → ``file:<new>`` (other entity kinds unchanged)."""
    if entity.startswith("file:"):
        return "file:" + renames.get(entity[5:], entity[5:])
    return entity


def _members(f: Finding, renames: Mapping[str, str]) -> frozenset[str]:
    modules = [e for e in f.entity_ids if e.startswith("module:")]
    chosen = modules or [e for e in f.entity_ids if e.startswith("file:")] or list(f.entity_ids)
    return frozenset(translate(e, renames) for e in chosen)


def _label(members: frozenset[str]) -> str:
    return ", ".join(sorted(m.split(":", 1)[-1] for m in members)) or "–"


def match_findings(
    base: Sequence[Finding], head: Sequence[Finding], renames: Mapping[str, str]
) -> tuple[FindingDelta, ...]:
    head_by_fp = {f.fingerprint: f for f in head}
    unmatched_head = dict(head_by_fp)
    result: list[FindingDelta] = []
    unmatched_base: list[Finding] = []
    for b in sorted(base, key=lambda f: f.fingerprint):
        h = unmatched_head.pop(b.fingerprint, None)
        if h is None and renames:
            ids = list(b.entity_ids)
            try:
                structural = b.fingerprint == fingerprint(b.rule_id, structural_anchor(ids))
            except ValueError:
                structural = False
            if structural:
                moved = fingerprint(b.rule_id, structural_anchor(translate(e, renames) for e in ids))
                h = unmatched_head.pop(moved, None)
        if h is None:
            unmatched_base.append(b)
            continue
        status: FindingStatus = "changed" if h.severity != b.severity else "persisting"
        facts: tuple[str, ...] = (
            (f"Schwere: {b.severity.value} → {h.severity.value}",) if status == "changed" else ()
        )
        result.append(
            FindingDelta(
                fingerprint=h.fingerprint,
                base_fingerprint=b.fingerprint if b.fingerprint != h.fingerprint else None,
                rule_id=h.rule_id,
                status=status,
                title=h.title,
                facts=facts,
            )
        )
    # cycles with changed membership
    base_cycles = [b for b in unmatched_base if b.rule_id in CYCLE_RULES]
    used: set[str] = set()
    for h in sorted(unmatched_head.values(), key=lambda f: f.fingerprint):
        if h.rule_id not in CYCLE_RULES:
            continue
        hm = _members(h, {})
        best: tuple[float, int, str, Finding] | None = None
        for b in base_cycles:
            if b.fingerprint in used or b.rule_id != h.rule_id:
                continue
            bm = _members(b, renames)
            common = len(hm & bm)
            if common == 0:
                continue
            key = (-jaccard(hm, bm), -common, b.fingerprint, b)
            if best is None or key[:3] < best[:3]:
                best = key
        if best is None:
            continue
        b = best[3]
        used.add(b.fingerprint)
        bm = _members(b, renames)
        added, dropped = hm - bm, bm - hm
        kind = "Module" if any(m.startswith("module:") for m in hm | bm) else "Dateien"
        facts = tuple(
            text
            for text in (
                f"hinzugekommene {kind}: {_label(frozenset(added))}" if added else "",
                f"entfallene {kind}: {_label(frozenset(dropped))}" if dropped else "",
            )
            if text
        )
        result.append(
            FindingDelta(
                fingerprint=h.fingerprint,
                base_fingerprint=b.fingerprint,
                rule_id=h.rule_id,
                status="changed" if added or dropped else "persisting",
                title=h.title,
                facts=facts,
            )
        )
        del unmatched_head[h.fingerprint]
    for h in sorted(unmatched_head.values(), key=lambda f: f.fingerprint):
        result.append(FindingDelta(fingerprint=h.fingerprint, rule_id=h.rule_id, status="new", title=h.title))
    for b in unmatched_base:
        if b.fingerprint not in used:
            result.append(
                FindingDelta(fingerprint=b.fingerprint, rule_id=b.rule_id, status="resolved", title=b.title)
            )
    order = {"new": 0, "changed": 1, "resolved": 2, "persisting": 3}
    return tuple(sorted(result, key=lambda d: (order[d.status], d.rule_id, d.fingerprint)))
