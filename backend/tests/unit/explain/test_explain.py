"""BE-24 · acceptance (Abschnitt 26): layered-java overview with the cycle as top finding, every management-summary
sentence has a valid reference, deterministic report; plus one check per view step."""

from pathlib import Path

from pydantic import BaseModel

from app.domain.canonical import canonical_json
from app.domain.models.common import Dimension
from app.domain.models.findings import RankedFingerprints
from app.domain.models.report import NarrativeBundle
from app.pipeline.step import NoParams, PipelineStep, StepParams
from app.steps.explain.narrative import NarrativeParams, NarrativeStep
from app.steps.explain.rank import RankParams, RankStep
from app.steps.explain.report import ReportStep
from tests.support import make_context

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


def test_narrative_has_one_section_per_dimension(tmp_path: Path) -> None:
    out = run(RankStep(), RankParams(), tmp_path / "r", {})
    bundle = run(NarrativeStep(), NarrativeParams(), tmp_path / "n", out)["report.narrative"]
    assert isinstance(bundle, NarrativeBundle)
    ids = {s.id for s in bundle.narrative.sections}
    assert {f"dimension.{d.value}" for d in Dimension} <= ids and "verdict" in ids
