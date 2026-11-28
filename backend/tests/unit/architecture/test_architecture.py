from app.domain.models.architecture import ArchitectureModel
from app.domain.models.common import Layer
from app.domain.models.views import ArchitectureLayersView, ArchitectureStyleView
from app.steps.architecture import ApiBypass, ArchitectureView, Conformance, ModelArchitecture
from tests.support import make_context


def test_layered_java_recognition(tmp_path):
    step = ModelArchitecture()
    result = step.run(make_context(step, tmp=tmp_path), step.Params()).artifacts["model.architecture"]
    assert isinstance(result, ArchitectureModel)
    assert result.style in {"layered", "mvc"}
    assert result.confidence > 0
    assert result.alternatives[0].fit == result.confidence
    assert any(layer is Layer.PRESENTATION for layer in result.file_layers.values())


def test_lower_layer_dependencies_have_evidence(tmp_path):
    step = Conformance()
    result = step.run(make_context(step, tmp=tmp_path), step.Params(minimum_layer_files=1))
    assert any(
        finding.rule_id == "ARCH-003" and finding.primary_span is not None and finding.fix is not None
        for finding in result.findings
    )
    assert result.metrics is not None
    assert 0 < result.metrics.repo_value("conformance") < 1


def test_module_api_bypass_targets_inventory(tmp_path):
    step = ApiBypass()
    result = step.run(make_context(step, tmp=tmp_path), step.Params())
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.rule_id == "ARCH-007"
    assert "module:inventory" in finding.entity_ids
    assert finding.facts[0].value == 0.8
    assert finding.primary_span is not None


def test_architecture_views_include_layers(tmp_path):
    step = ArchitectureView()
    result = step.run(make_context(step, tmp=tmp_path), step.Params())
    style = result.artifacts["view.architecture.style"]
    layers = result.artifacts["view.architecture.layers"]
    assert isinstance(style, ArchitectureStyleView)
    assert isinstance(layers, ArchitectureLayersView)
    assert style.banner.style == "layered"
    assert any("module:order" in layer.modules for layer in layers.layers)
