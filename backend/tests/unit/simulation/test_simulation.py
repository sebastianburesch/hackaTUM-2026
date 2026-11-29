"""BE-22: the impact model gives every finding an expected impact, an effort and the one priority."""

import pytest
from pydantic import BaseModel

from app.domain.models.findings import FindingList
from app.pipeline.step import NoParams
from app.steps.grading.scores import ScoresParams, ScoresStep
from app.steps.simulation.steps import ImpactStep
from tests.support import make_context

FIXTURE = "layered-java"


@pytest.fixture(scope="module")
def outputs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, BaseModel]:
    tmp = tmp_path_factory.mktemp("be22")
    scores_step = ScoresStep()
    scores = scores_step.run(make_context(scores_step, FIXTURE, tmp=tmp / "s"), ScoresParams()).artifacts[
        "scores"
    ]
    impact = ImpactStep()
    out: dict[str, BaseModel] = {"scores": scores}
    out.update(
        impact.run(make_context(impact, FIXTURE, tmp=tmp / "i", extra_inputs=out), NoParams()).artifacts
    )
    return out


def test_ranked_findings_are_sorted_by_priority_with_effort(outputs: dict[str, BaseModel]) -> None:
    ranked = outputs["findings.ranked_input"]
    assert isinstance(ranked, FindingList) and ranked.findings
    priorities = [f.priority for f in ranked.findings]
    assert priorities == sorted(priorities, reverse=True)
    assert all(f.effort is not None for f in ranked.findings)
    assert set(outputs) == {"scores", "findings.ranked_input"}
