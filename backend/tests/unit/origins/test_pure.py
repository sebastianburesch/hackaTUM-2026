"""Finding origins (CCR-0141): classification completeness, snapshot window, PR subject parsing."""

from datetime import UTC, datetime

import pytest

from app.contracts.steps import STEP_SPECS
from app.domain.models.common import CodeSpan, Dimension, Severity
from app.domain.models.findings import Finding
from app.domain.models.timeline import SnapshotRef
from app.origins.classify import STEP_KINDS
from app.origins.pulls import pr_number
from app.origins.window import find_window


def finding(
    fp: str = "0123456789abcdef", sha: str = "a" * 40, path: str = "src/a.py", line: int = 1
) -> Finding:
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
        entity_ids=("module:a",),
        primary_span=CodeSpan(path=path, start_line=line, end_line=line, commit_sha=sha),
        facts=(),
    )


def snap(i: int) -> SnapshotRef:
    return SnapshotRef(sha=f"{i:040x}", date=datetime(2024, i, 1, tzinfo=UTC), is_head=False)


def test_every_findings_producer_is_classified() -> None:
    producers = {
        key.removeprefix("findings/")
        for spec in STEP_SPECS
        for key in spec.provides
        if key.startswith("findings/") and key != "findings/*"
    }
    assert producers, "no findings producers found"
    assert sorted(producers - set(STEP_KINDS)) == []


SNAPS = [snap(i) for i in range(1, 6)]


@pytest.mark.parametrize(
    ("present", "first", "last", "reintroduced"),
    [
        ([False, False, True, True, True], 3, 2, False),  # unbroken run
        ([True, False, False, True, True], 4, 3, True),  # present earlier, gone, back again
        ([True, True, True, True, True], 1, None, False),  # present since the oldest snapshot
        ([False, None, True, None, True], 3, 1, False),  # snapshots without stored findings are skipped
    ],
)
def test_window(present: list[bool | None], first: int, last: int | None, reintroduced: bool) -> None:
    by_sha = {s.sha: (finding(sha=s.sha) if p else p) for s, p in zip(SNAPS, present, strict=True)}
    window = find_window(SNAPS, by_sha.__getitem__)
    assert window is not None
    assert window.first_with == snap(first)
    assert window.last_without == (snap(last) if last else None)
    assert window.reintroduced is reintroduced
    assert window.first_finding.primary_span is not None
    assert window.first_finding.primary_span.commit_sha == snap(first).sha


def test_window_needs_the_finding_at_head() -> None:
    assert find_window(SNAPS, lambda sha: False) is None


@pytest.mark.parametrize(
    ("subject", "number"),
    [
        ("Merge pull request #12 from dev/feature", 12),
        ("Add order export (#13)", 13),
        ("Merge branch 'feature' into 'main'", None),  # GitLab: number is in the body ("See merge request …")
        ("Fix typo in README", None),
        ("Refers to #14 somewhere", None),
        ("x" * 10_000 + " (#15)", None),  # cut to 1 000 characters before matching
        ("", None),
    ],
)
def test_pr_number(subject: str, number: int | None) -> None:
    assert pr_number(subject) == number
