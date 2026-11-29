"""BE-26: a grown cycle is ``changed`` (not "resolved + new") and the waterfall sums exactly to the score delta."""

import fnmatch
from datetime import UTC, datetime
from typing import Any, TypeVar

from pydantic import BaseModel

from app.comparison import ComparisonContext, compare
from app.domain.fingerprint import fingerprint, structural_anchor
from app.domain.models.analysis import StructureSummary
from app.domain.models.common import Dimension
from app.domain.models.findings import FindingList
from app.domain.models.graph import CodeGraph
from app.domain.models.history import RepoHead
from app.domain.models.scores import ScoreSet
from app.domain.models.timeline import SnapshotRef
from app.pipeline.rules import load_rule_catalog
from app.ports.artifacts import MissingArtifact
from tests.support import BACKEND_DIR, load_fixture_artifacts

T = TypeVar("T", bound=BaseModel)
KEYS = (
    "scores",
    "repo.head",
    "findings.all",
    "structure.summary",
    "model.graph",
    "model.modules",
    "complexity.functions",
    "universal.files",
    "quality.style",
    "evolution.process",
    "evolution.survival",
    "evolution.hotspots",
    "history.commits",
    "metrics/*",
)


class DictReader:
    """Minimal ``ArtifactReader`` over in-memory artifacts (stands in for ``StoredAnalysisReader``)."""

    def __init__(self, artifacts: dict[str, BaseModel]) -> None:
        self._a = artifacts

    def get(self, key: str, model: type[T]) -> T:
        found = self.maybe(key, model)
        if found is None:
            raise MissingArtifact(key)
        return found

    def maybe(self, key: str, model: type[T]) -> T | None:
        value = self._a.get(key)
        assert value is None or isinstance(value, model)
        return value

    def has(self, key: str) -> bool:
        return key in self._a

    def keys(self, pattern: str) -> tuple[str, ...]:
        return tuple(sorted(k for k in self._a if fnmatch.fnmatchcase(k, pattern)))

    def glob(self, pattern: str, model: type[T]) -> dict[str, T]:
        return {k: self.get(k, model) for k in self.keys(pattern)}

    def content_hash(self, key: str) -> str:
        return key

    def snapshots(self) -> tuple[str, ...]:
        return ()

    def at(self, snapshot_sha: str) -> "DictReader":
        return self

    def raw(self, key: str) -> bytes:
        return b""


class NoLinks:
    def file_url(self, span: Any) -> str | None:
        return None

    def commit_url(self, repo: str, sha: str) -> str | None:
        return None

    def compare_url(self, repo: str, base: str, head: str) -> str | None:
        return None

    def pull_request_url(self, repo: str, number: int) -> str | None:
        return None


def _with_cycle_state(
    art: dict[str, BaseModel], *, cycle: bool, extra_member: str | None = None
) -> dict[str, BaseModel]:
    """Variant of ``layered-java``: without the order⇄payment cycle (edge payment → order removed, better
    modularity) or with a grown cycle (one more member module)."""
    out = dict(art)
    structure = art["structure.summary"]
    graph = art["model.graph"]
    findings = art["findings.all"]
    scores = art["scores"]
    assert isinstance(structure, StructureSummary) and isinstance(graph, CodeGraph)
    assert isinstance(findings, FindingList) and isinstance(scores, ScoreSet)
    if not cycle:
        out["structure.summary"] = structure.model_copy(
            update={
                "cycles": (),
                "module_cycle_count": 0,
                "module_cycle_count_product": 0,
                "largest_module_cycle": 0,
                "code_share_in_module_cycles": 0.0,
                "violation_count": 1,
                "conformance": 0.9,
                "propagation_cost_file": 0.12,
                "propagation_cost_file_product": 0.12,
            }
        )
        out["model.graph"] = graph.model_copy(
            update={
                "edges": tuple(
                    e
                    for e in graph.edges
                    if not (e.source == "module:payment" and e.target == "module:order")
                )
            }
        )
        out["findings.all"] = FindingList(
            findings=tuple(f for f in findings.findings if f.rule_id != "ARCH-001")
        )
        dims = tuple(
            d.model_copy(update={"rating": 3.4, "score": 58.0, "grade": "C"})
            if d.dimension is Dimension.MODULARITY
            else d
            for d in scores.dimensions
        )
        rating = round(sum(scores.weights[d.dimension] * (d.rating or 0.0) for d in dims), 6)
        out["scores"] = scores.model_copy(
            update={
                "dimensions": dims,
                "overall": scores.overall.model_copy(
                    update={"rating": rating, "score": round((rating - 0.5) / 5 * 100, 6)}
                ),
            }
        )
    if extra_member is not None:
        changed = []
        for f in findings.findings:
            if f.rule_id == "ARCH-001":
                ids = tuple(sorted((*f.entity_ids, extra_member)))
                f = f.model_copy(
                    update={"entity_ids": ids, "fingerprint": fingerprint("ARCH-001", structural_anchor(ids))}
                )
                changed.append(f)
        out["findings/analyze.cycles"] = FindingList(findings=tuple(changed))
    return out


def _run(base: dict[str, BaseModel], head: dict[str, BaseModel]) -> Any:
    bh, hh = base["repo.head"], head["repo.head"]
    assert isinstance(bh, RepoHead) and isinstance(hh, RepoHead)
    ctx = ComparisonContext(
        base=DictReader(base),
        head=DictReader(head),
        analysis_id="analysis",
        base_snapshot=SnapshotRef(sha=bh.sha, date=bh.committer_date),
        head_snapshot=SnapshotRef(sha=hh.sha, date=hh.committer_date, is_head=True),
        git=None,
        links=NoLinks(),
        rules=load_rule_catalog(BACKEND_DIR / "rules"),
        seed=7,
    )
    return compare(ctx)


def _fixture() -> dict[str, BaseModel]:
    art = dict(load_fixture_artifacts("layered-java", KEYS))
    findings = art["findings.all"]
    assert isinstance(findings, FindingList)
    art["findings/analyze.cycles"] = FindingList(findings=tuple(f for f in findings.findings if f.rule_id == "ARCH-001"))
    return art


def _earlier(art: dict[str, BaseModel]) -> dict[str, BaseModel]:
    head = art["repo.head"]
    assert isinstance(head, RepoHead)
    date = datetime(2025, 2, 20, tzinfo=UTC)
    return {
        **art,
        "repo.head": head.model_copy(update={"sha": "b" * 40, "committer_date": date, "author_date": date}),
    }


def test_grown_cycle_is_changed_not_resolved_and_new() -> None:
    base = _fixture()
    head = _with_cycle_state(base, cycle=True, extra_member="module:shipping")
    result = _run(_earlier(base), head)
    cycle = next(f for f in result.findings if f.rule_id == "ARCH-001")
    assert cycle.status == "changed" and cycle.base_fingerprint is not None
    assert cycle.facts == ("added modules: shipping",)
    assert not any(f.status in ("new", "resolved") for f in result.findings)
    total = sum(i.contribution for i in result.waterfall.items)
    assert round(total, 6) == round(result.waterfall.head_score - result.waterfall.base_score, 6)


