from app.domain.models.graph import CodeGraph, EdgeKind, ModulePartition
from app.domain.models.metrics import MetricTable
from app.steps.model import Graph, Modules
from tests.support import make_context


def test_layered_java_graph_projects_order_payment_cycle(tmp_path):
    step = Graph()
    ctx = make_context(step, tmp=tmp_path)
    result = step.run(ctx, step.Params()).artifacts["model.graph"]
    assert isinstance(result, CodeGraph)
    edges = {
        (edge.source, edge.target): edge
        for edge in result.edges
        if edge.kind in {EdgeKind.IMPORTS, EdgeKind.REFERENCES}
        and edge.source.startswith("module:")
        and edge.target.startswith("module:")
    }
    assert ("module:order", "module:payment") in edges
    assert ("module:payment", "module:order") in edges
    assert edges["module:order", "module:payment"].evidence[0].path.endswith("/OrderService.java")
    assert step.run(ctx, step.Params()).artifacts["model.graph"] == result


def test_module_partition_is_seeded_and_reports_quality(tmp_path):
    step = Modules()
    ctx = make_context(step, tmp=tmp_path)
    result = step.run(ctx, step.Params())
    partition = result.artifacts["model.modules"]
    assert isinstance(partition, ModulePartition)
    assert {"order", "payment", "inventory"} <= {module.name for module in partition.modules}
    assert partition.ami is not None
    assert partition.nmi is not None
    assert partition.clusters.keys() == partition.assignment.keys()
    assert isinstance(result.metrics, MetricTable)
    assert result.metrics.repo_value("modularity_q") == partition.modularity_q
    assert step.run(ctx, step.Params()).artifacts["model.modules"] == partition
