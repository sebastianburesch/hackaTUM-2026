import pytest

from app.domain.models.analysis import StructureSummary
from app.domain.models.graph import CodeGraph, EdgeKind, MisplacedCandidate, ModulePartition
from app.domain.models.history import CoChangePair, CoChangeTable
from app.domain.models.metrics import MetricTable
from app.domain.models.views import ArchitectureInsightsView
from app.steps.structure import BlastRadius, Coupling, Cycles, Erosion, Insights, Propagation, Summary
from tests.support import load_fixture_artifacts, make_context


def test_layered_java_cycle_has_cut_and_shortest_return_path(tmp_path):
    step = Cycles()
    result = step.run(make_context(step, tmp=tmp_path), step.Params())
    output = [finding for finding in result.findings if finding.rule_id == "ARCH-001"]
    assert len(output) == 1
    finding = output[0]
    assert finding.entity_ids == ("module:order", "module:payment")
    assert finding.fix is not None
    assert len(finding.fix.actions) == 1
    assert len(finding.edge_ids) == 2
    assert finding.primary_span is not None


def test_layered_java_coupling_reports_fan_counts(tmp_path):
    step = Coupling()
    result = step.run(make_context(step, tmp=tmp_path), step.Params())
    assert isinstance(result.metrics, MetricTable)
    assert result.metrics.values("fan_out")["module:order"] >= 1
    assert result.metrics.values("pagerank")["module:payment"] > 0


def test_propagation_matches_hand_count_for_fixture_cycle(tmp_path):
    step = Propagation()
    graph = load_fixture_artifacts("layered-java", ("model.graph",))["model.graph"]
    assert isinstance(graph, CodeGraph)
    result = step.run(make_context(step, tmp=tmp_path), step.Params())
    assert isinstance(result.metrics, MetricTable)
    assert result.metrics.repo_value("propagation_cost_file") == pytest.approx(50 / 289)


def test_blast_radius_uses_conditional_probability(tmp_path):
    step = BlastRadius()
    graph = load_fixture_artifacts("layered-java", ("model.graph",))["model.graph"]
    assert isinstance(graph, CodeGraph)
    edge = next(
        e
        for e in graph.edges
        if e.kind is EdgeKind.IMPORTS and e.source.startswith("file:") and e.target.startswith("file:")
    )
    a, b = sorted((edge.source, edge.target))
    change = CoChangeTable(
        window_days=365,
        min_shared_revisions=2,
        revisions={a: 6, b: 3},
        pairs=(
            CoChangePair(
                a=a,
                b=b,
                shared_revisions=2,
                degree=0.66,
                support=0.2,
                confidence_ab=1 / 3,
                confidence_ba=2 / 3,
                coupling_min=0.66,
            ),
        ),
    )
    result = step.run(
        make_context(step, tmp=tmp_path, extra_inputs={"history.cochange": change}), step.Params()
    )
    assert isinstance(result.metrics, MetricTable)
    assert result.metrics.values("expected_blast_radius")[edge.target] == pytest.approx(
        1 / 3 if edge.target == a else 2 / 3
    )


def test_erosion_reports_misplaced_candidate(tmp_path):
    step = Erosion()
    partition = load_fixture_artifacts("layered-java", ("model.modules",))["model.modules"]
    assert isinstance(partition, ModulePartition)
    suspect = next(file for file, group in partition.assignment.items() if group == "module:order")
    modified = partition.model_copy(
        update={
            "misplaced": (
                MisplacedCandidate(
                    file_id=suspect,
                    current_module="module:order",
                    suggested_module="module:payment",
                    edge_share=0.8,
                    confidence=0.75,
                ),
            )
        }
    )
    output = step.run(
        make_context(step, tmp=tmp_path, extra_inputs={"model.modules": modified}), step.Params()
    )
    assert output.findings[0].rule_id == "ARCH-008"
    assert output.findings[0].is_candidate


def test_summary_includes_cycle(tmp_path):
    step = Summary()
    output = step.run(make_context(step, tmp=tmp_path), step.Params()).artifacts["structure.summary"]
    assert isinstance(output, StructureSummary)
    assert output.module_cycle_count == 1
    assert output.largest_module_cycle == 2


def test_insights_map_cycle_and_findings(tmp_path):
    step = Insights()
    output = step.run(make_context(step, tmp=tmp_path), step.Params()).artifacts["view.architecture.insights"]
    assert isinstance(output, ArchitectureInsightsView)
    assert any(
        c.source == "module:order" and c.target == "module:payment" and c.in_cycle for c in output.area_matrix
    )
    assert output.heaviest_modules
