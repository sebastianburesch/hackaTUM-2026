"""BE-17 · one targeted test per step against the fixture artefacts (Abschnitt 0.5)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel

from app.domain.models.history import CommitLog, CommitRecord, FileChange, RepoHead
from app.domain.models.testing import TestInventory, TestSummary
from app.ports.services import DataSnapshot
from app.steps.testing.analysis import AnalyzeTestsStep
from app.steps.testing.inventory import ParseTestsStep, subject_name
from tests.support import load_fixture_artifacts, make_context

PAYMENT = "src/main/java/de/example/shop/payment/PaymentService.java"
ORDER_SERVICE = "src/main/java/de/example/shop/order/OrderService.java"


def _head() -> RepoHead:
    head = load_fixture_artifacts("layered-java", ["repo.head"])["repo.head"]
    assert isinstance(head, RepoHead)
    return head


def test_parse_tests_detects_framework_kind_and_referenced_production_file(tmp_path: Path) -> None:
    step = ParseTestsStep()
    inventory = step.run(make_context(step, tmp=tmp_path), step.Params()).artifacts["tests.inventory"]
    assert isinstance(inventory, TestInventory)
    [test] = inventory.files
    assert (test.path, test.framework, test.kind) == (
        "src/test/java/de/example/shop/order/OrderServiceTest.java",
        "junit5",
        "unit",
    )
    assert test.referenced_files == (ORDER_SERVICE,)
    assert [subject_name(p) for p in ("FooTest.java", "foo.spec.ts", "test_foo.py", "foo_test.go")] == [
        "Foo"
    ] + ["foo"] * 3


def test_analyze_tests_estimates_referencing_and_flags_untested_modules_and_falling_coevolution(
    tmp_path: Path,
) -> None:
    head = _head()
    commits = []
    # 8 months, 4 production commits each; the share that also touches a test falls from 4/4 to 0/4
    for month in range(8):
        for i in range(4):
            files = [FileChange(path=PAYMENT, added=1, deleted=0)]
            if i < 4 - month // 2:
                files.append(
                    FileChange(path="src/test/java/de/example/shop/order/OrderServiceTest.java", added=1)
                )
            commits.append(
                CommitRecord(
                    sha=f"{month:02d}{i:02d}".ljust(40, "a"),
                    parents=(),
                    author_id="author:abc",
                    author_date=head.committer_date - timedelta(days=30 * (7 - month) + i),
                    committer_date=head.committer_date - timedelta(days=30 * (7 - month) + i),
                    subject="change",
                    files=tuple(files),
                )
            )
    log = CommitLog(head_sha=head.sha, commits=tuple(reversed(commits)))
    step = AnalyzeTestsStep()
    result = step.run(make_context(step, tmp=tmp_path, extra_inputs={"history.commits": log}), step.Params())
    summary = result.artifacts["tests.summary"]
    assert isinstance(summary, TestSummary)
    assert summary.static_reference_share == 0.0625  # 1 of 16 production files, statically estimated
    assert summary.static_reference_2hop_share is not None and summary.static_reference_2hop_share > 0.0625
    assert summary.coevolution is not None and 0 < summary.coevolution < 1
    tst001 = sorted(f.entity_ids[0] for f in result.findings if f.rule_id == "TST-001")
    assert tst001 == ["module:customer", "module:inventory", "module:payment"]
    assert [f.rule_id for f in result.findings].count("TST-002") == 1
    assert not any("coverage" in (f.title + f.summary).lower() for f in result.findings)


class FakeCodecov:
    def __init__(self, documents: dict[str, dict[str, object]]) -> None:
        self.documents = documents
        self.queries: list[BaseModel] = []

    def get(self, source_id: str, query: BaseModel) -> DataSnapshot:
        assert source_id == "codecov"
        self.queries.append(query)
        sha = query.model_dump()["sha"]
        content = json.dumps(self.documents.get(sha, {"commitid": sha, "totals": None})).encode()
        return DataSnapshot(
            id="snap",
            source=source_id,
            fetched_at=datetime(2025, 1, 1, tzinfo=UTC),
            content_hash="x",
            content=content,
        )

    def used(self) -> tuple[DataSnapshot, ...]:
        return ()


