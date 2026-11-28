"""BE-22 acceptance (Abschnitt 26): BREAK_CYCLE on ``layered-java`` gives a traceable grade change; the plan is a
greedy re-simulation; Python reproduces the shared simulator vectors (TS parity); the grading exists only once."""

import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.domain.models.common import Dimension
from app.domain.models.findings import FindingList
from app.domain.models.measures import MeasureList, MeasurePlan, MeasureType, SimulatorPayload
from app.domain.models.scores import ScoreSet
from app.domain.models.views import PlanView
from app.pipeline.step import NoParams
from app.steps.grading.scores import ScoresParams, ScoresStep
from app.steps.simulation._common import build_model
from app.steps.simulation.steps import ImpactStep, PlanParams, PlanStep, PlanViewStep
from tests.support import make_context
from tests.unit.simulation.vectors import VECTORS, build_vectors

FIXTURE = "layered-java"


@pytest.fixture(scope="module")
def outputs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, BaseModel]:
    """Real BE-21 scores (the fixture scores are pre-rated, i.e. have no metric a measure could change)."""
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
    plan = PlanStep()
    out.update(plan.run(make_context(plan, FIXTURE, tmp=tmp / "p", extra_inputs=out), PlanParams()).artifacts)
    view = PlanViewStep()
    out.update(view.run(make_context(view, FIXTURE, tmp=tmp / "v", extra_inputs=out), NoParams()).artifacts)
    return out


def test_break_cycle_gives_traceable_grade_change(outputs: dict[str, BaseModel], tmp_path: Path) -> None:
    measures = outputs["measures.candidates"]
    assert isinstance(measures, MeasureList)
    top = measures.measures[0]
    assert top.type is MeasureType.BREAK_CYCLE
    # the cut edge is the weighted FAS edge order → payment (1 import site vs. 2 back), inverted per DIP
    assert [(a.kind, a.label) for a in top.actions] == [
        ("invert_edge", "OrderService.java → PaymentService.java")
    ]
    modularity = next(i for i in top.expected_impact if i.dimension == Dimension.MODULARITY)
    overall = next(i for i in top.expected_impact if i.dimension == "overall")
    assert modularity.to_score > modularity.from_score
    assert overall.to_score > overall.from_score
    # same single scoring function: the simulator baseline equals the stored scores
    scores = outputs["scores"]
    assert isinstance(scores, ScoreSet)
    step = ImpactStep()
    model = build_model(make_context(step, FIXTURE, tmp=tmp_path, extra_inputs={"scores": scores}))
    assert model.simulator.baseline.overall.score == scores.overall.score
    assert overall.from_score == scores.overall.score
    # findings carry impact, effort and priority; the cycle ranks first
    ranked = outputs["findings.ranked_input"]
    assert isinstance(ranked, FindingList)
    assert ranked.findings[0].rule_id == "ARCH-001"
    assert all(f.effort is not None and f.priority > 0 for f in ranked.findings)
    payload = outputs["simulator.payload"]
    assert isinstance(payload, SimulatorPayload)
    assert payload.baseline.modules_in_cycles == 2
    assert payload.scenarios[-1].k == "all" and payload.scenarios[-1].metrics.modules_in_cycles == 0


def test_plan_is_greedy_with_cumulative_grade_path(outputs: dict[str, BaseModel]) -> None:
    plan, view = outputs["report.plan"], outputs["view.plan"]
    assert isinstance(plan, MeasurePlan) and isinstance(view, PlanView)
    assert plan.steps and plan.steps[0].measure_id.startswith("m-break_cycle-")
    overall = [next(i for i in s.cumulative_impact if i.dimension == "overall").to_score for s in plan.steps]
    assert overall == sorted(overall) and len(set(overall)) == len(overall)
    assert len(plan.grade_path) == len(plan.steps) + 1 and plan.grade_path[-1] in "ABCDE"
    assert plan.statement.startswith(f"Mit Maßnahmen 1–{len(plan.steps)}")
    assert {p.measure_id for p in plan.matrix} == {m.id for m in plan.measures}
    assert view.simulator_available and view.statement == plan.statement


def test_simulator_vectors_are_reproduced() -> None:
    """Python side of the parity contract; the TS side (``sim.ts``) must match the same file exactly."""
    assert json.loads(VECTORS.read_text()) == build_vectors()
