"""BE-24 · acceptance (Abschnitt 26): layered-java overview with the cycle as top finding, every management-summary
sentence has a valid reference, deterministic report; plus one check per view step."""

from pathlib import Path

from pydantic import BaseModel

from app.domain.canonical import canonical_json
from app.domain.models.common import Dimension
from app.domain.models.findings import FindingList, RankedFingerprints
from app.domain.models.report import NarrativeBundle, Report
from app.domain.models.views import DimensionView, FindingsIndexView, MethodologyView, OverviewView
from app.pipeline.rules import load_rule_catalog
from app.pipeline.step import NoParams, PipelineStep, StepParams
from app.steps.explain.narrative import NarrativeParams, NarrativeStep
from app.steps.explain.rank import RankParams, RankStep
from app.steps.explain.report import ReportStep
from app.steps.explain.views import (
    DimensionViewParams,
    DimensionViewsStep,
    FindingsIndexViewStep,
    MethodologyViewStep,
    OverviewViewStep,
)
from tests.support import RULES_DIR, load_fixture_artifacts, make_context

FIXTURE = "layered-java"


def run(
    step: PipelineStep, params: StepParams, tmp: Path, extra: dict[str, BaseModel]
) -> dict[str, BaseModel]:
    return dict(step.run(make_context(step, FIXTURE, tmp=tmp, extra_inputs=extra), params).artifacts)


def pipeline(tmp: Path) -> dict[str, BaseModel]:
    """rank → narrative → report with the real BE-24 outputs chained (everything else from fixtures)."""
    out = run(RankStep(), RankParams(), tmp / "rank", {})
    out |= run(NarrativeStep(), NarrativeParams(), tmp / "narrative", out)
    out |= run(ReportStep(), NoParams(), tmp / "report", out)
    return out


def test_layered_java_report_has_cycle_on_top_and_referenced_summary(tmp_path: Path) -> None:
    out = pipeline(tmp_path)
    report = out["report"]
    assert isinstance(report, Report)
    findings = load_fixture_artifacts(FIXTURE, ["findings.ranked_input"])["findings.ranked_input"]
    assert isinstance(findings, FindingList)
    by_fp = {f.fingerprint: f for f in findings.findings}
    assert by_fp[report.top_findings[0]].rule_id == "ARCH-001"

    metrics = load_rule_catalog(RULES_DIR).metrics
    valid = {
        "dimension": {d.value for d in Dimension},
        "finding": set(by_fp),
        "metric": set(metrics),
        "calibration": {"evolution.calibration"},
        "view": set(report.views.keys),
    }
    sentences = report.management_summary.sentences
    assert len(sentences) == 3
    for sentence in sentences:
        assert sentence.refs, sentence.text
        assert all(ref.id in valid[ref.kind] for ref in sentence.refs), sentence
    assert report.overall.verdict.startswith(f"Gesamtnote {report.overall.grade.value}")
    assert all(d.reason for d in report.dimensions)


def test_report_is_deterministic(tmp_path: Path) -> None:
    first = pipeline(tmp_path / "a")["report"]
    second = pipeline(tmp_path / "b")["report"]
    assert canonical_json(first) == canonical_json(second)


def test_rank_bundles_findings_at_the_same_node(tmp_path: Path) -> None:
    ranked = run(RankStep(), RankParams(), tmp_path, {})["report.top_findings"]
    assert isinstance(ranked, RankedFingerprints)
    assert 0 < len(ranked.top) <= 5 and [e.rank for e in ranked.fix_first] == list(
        range(1, len(ranked.fix_first) + 1)
    )
    priorities = [e.priority for e in ranked.fix_first]
    assert priorities == sorted(priorities, reverse=True)


def test_views(tmp_path: Path) -> None:
    out = pipeline(tmp_path)
    overview = run(OverviewViewStep(), NoParams(), tmp_path / "o", out)["view.overview"]
    assert isinstance(overview, OverviewView)
    assert overview.top_findings[0].rule_id == "ARCH-001" and overview.hero.grade_label
    index = run(FindingsIndexViewStep(), NoParams(), tmp_path / "i", out)["view.findings_index"]
    assert isinstance(index, FindingsIndexView) and index.total == sum(f.count for f in index.severities)
    dims = run(DimensionViewsStep(), DimensionViewParams(), tmp_path / "d", out)
    knowledge = dims["view.dimension.knowledge"]
    assert isinstance(knowledge, DimensionView) and knowledge.not_iso_note
    assert len(dims) == len(Dimension)
    methodology = run(MethodologyViewStep(), NoParams(), tmp_path / "m", out)["view.methodology"]
    assert isinstance(methodology, MethodologyView)
    assert all(t.source for t in methodology.thresholds) and methodology.security_promise


def test_narrative_has_one_section_per_dimension(tmp_path: Path) -> None:
    out = run(RankStep(), RankParams(), tmp_path / "r", {})
    bundle = run(NarrativeStep(), NarrativeParams(), tmp_path / "n", out)["report.narrative"]
    assert isinstance(bundle, NarrativeBundle)
    ids = {s.id for s in bundle.narrative.sections}
    assert {f"dimension.{d.value}" for d in Dimension} <= ids and "verdict" in ids
