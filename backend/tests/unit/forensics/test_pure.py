"""Erosion forensics (CCR-0142): rule table, lineage, sides on real fixture artefacts, statistics, claim levels."""

from datetime import UTC, datetime

import pytest
from scipy import stats as sps

from app.contracts.stages import Scope
from app.contracts.steps import STEP_SPEC_BY_ID
from app.domain.algorithms.stats import benjamini_hochberg, rate_test
from app.domain.models.common import CodeSpan, Dimension, Severity
from app.domain.models.findings import Finding, FindingList
from app.domain.models.forensics import ErosionCost
from app.domain.models.graph import CodeGraph, ModulePartition
from app.domain.models.origins import FindingOrigin, OriginCommit
from app.domain.models.timeline import SnapshotRef
from app.forensics import claims
from app.forensics.lineage import lineage_lookup, predecessor
from app.forensics.objects import RULES, nodes_of
from app.forensics.sides import sides
from app.origins.window import find_window
from tests.support import load_fixture_artifacts


def cycle(fp: str, modules: list[str], sha: str, lines: list[tuple[str, int]]) -> Finding:
    spans = [CodeSpan(path=p, start_line=n, end_line=n, commit_sha=sha) for p, n in lines]
    return Finding(
        fingerprint=fp,
        rule_id="ARCH-001",
        module_id="be-11",
        title="Cycle",
        summary="",
        dimension=Dimension.MODULARITY,
        category="architecture",
        severity=Severity.HIGH,
        confidence=1.0,
        entity_ids=tuple(f"module:{m}" for m in modules),
        primary_span=spans[0],
        occurrences=tuple(spans[1:]),
        facts=(),
    )


def test_every_erosion_rule_comes_from_a_snapshot_scope_step() -> None:
    for rule, (step, _kind) in RULES.items():
        assert STEP_SPEC_BY_ID[step].scope is Scope.SNAPSHOT, rule


def test_lineage_finds_the_smaller_predecessor_with_its_own_spans() -> None:
    s = [SnapshotRef(sha=f"{i:040x}", date=datetime(2023, i, 1, tzinfo=UTC)) for i in (1, 2, 3)]
    small = cycle("00000000000000a1", ["a", "b"], s[1].sha, [("src/a.py", 2), ("src/b.py", 2)])
    grown_old = cycle("00000000000000b2", ["a", "b", "c"], s[2].sha, [("src/a.py", 2), ("src/c.py", 1)])
    unrelated = cycle("00000000000000c3", ["x", "y"], s[1].sha, [("src/x.py", 1), ("src/y.py", 1)])
    stored = {s[0].sha: FindingList(findings=()), s[1].sha: FindingList(findings=(unrelated, small))}
    stored[s[2].sha] = FindingList(findings=(grown_old,))
    assert predecessor(grown_old, "module_cycle", [unrelated, small]) == small
    lookup = lineage_lookup(grown_old, "module_cycle", stored.get)
    assert lookup(s[1].sha) == small
    assert lookup(s[0].sha) is False
    window = find_window(s, lookup)
    assert window is not None and window.first_with == s[1] and window.last_without == s[0]
    assert window.first_finding.primary_span is not None
    assert window.first_finding.primary_span.commit_sha == s[1].sha  # the old shape's own lines


def test_sides_of_the_fixture_cycle_are_its_two_modules() -> None:
    art = load_fixture_artifacts("layered-java", ["model.graph", "model.modules", "findings/analyze.cycles"])
    graph, partition, found = art["model.graph"], art["model.modules"], art["findings/analyze.cycles"]
    assert (
        isinstance(graph, CodeGraph)
        and isinstance(partition, ModulePartition)
        and isinstance(found, FindingList)
    )
    finding = next(f for f in found.findings if f.rule_id == "ARCH-001")
    result = sides(finding, "module_cycle", graph, partition)
    assert len(result) == 2 and all(result)
    for side in result:
        assert len({partition.assignment[f"file:{p}"] for p in side}) == 1
    assert nodes_of(finding, "module_cycle") == ("module:order", "module:payment")


@pytest.mark.parametrize(
    ("k1", "e1", "k2", "e2"), [(12, 10.0, 3, 10.0), (8, 50.0, 2, 10.0), (5, 1.0, 0, 1.0)]
)
def test_rate_test_matches_scipy(k1: int, e1: float, k2: int, e2: float) -> None:
    expected = sps.binomtest(k1, k1 + k2, e1 / (e1 + e2), alternative="greater").pvalue
    assert rate_test(k1, e1, k2, e2) == pytest.approx(expected)


def test_rate_test_edge_cases() -> None:
    assert rate_test(3, 10.0, 1, 10.0) is None  # fewer than 5 events
    assert rate_test(10, 0.0, 1, 10.0) is None  # no exposure
    assert rate_test(10, 10.0, 1, 0.0) is None


def test_benjamini_hochberg_reference() -> None:
    q = benjamini_hochberg([0.01, None, 0.04, 0.03, 0.5])
    assert q[1] is None
    assert [q[0], q[2], q[3], q[4]] == pytest.approx([0.04, 0.04 * 4 / 3, 0.04 * 4 / 3, 0.5])


def _birth(confidence: str = "high") -> FindingOrigin:
    commit = OriginCommit(
        sha="a" * 40, date=datetime(2023, 2, 1, tzinfo=UTC), author_id="", subject="", url=None
    )
    return FindingOrigin(fingerprint="0" * 16, status="exact", confidence=confidence, commit=commit)  # type: ignore[arg-type]


def _cost(n: int, q_before: float | None, q_control: float | None, rr_control: float | None) -> ErosionCost:
    return ErosionCost(
        boundary_fixes_after=n,
        fixes_after=n,
        boundary_fixes_before=0,
        fixes_before=0,
        exposure_after=10.0,
        exposure_before=10.0,
        rate_after=1.0,
        rr_control=rr_control,
        q_before=q_before,
        q_control=q_control,
        boundary_share_after=0.5,
        control_files=12,
    )


def test_claim_levels_exactly_at_the_thresholds() -> None:
    assert claims.level(_birth(), _cost(10, 0.05, 0.05, 1.5)) == "strong"
    assert claims.level(_birth(), _cost(9, 0.05, 0.05, 1.5)) == "moderate"
    assert claims.level(_birth("medium"), _cost(10, 0.05, 0.05, 1.5)) == "moderate"
    assert claims.level(_birth(), _cost(10, 0.05, 0.05, 1.49)) == "moderate"
    assert claims.level(_birth(), _cost(5, None, 0.05, None)) == "moderate"
    assert claims.level(_birth(), _cost(4, 0.01, 0.01, 3.0)) == "descriptive"
    assert claims.level(_birth(), _cost(20, 0.051, None, None)) == "descriptive"
    assert claims.level(None, None) == "unknown"
