"""Contract tests (Abschnitt 18.3): registry, artifact types, producer uniqueness, rule catalog lint,
fixture validity, pipeline.yaml blocks, module packages."""

import importlib
from pathlib import Path

import pytest
import yaml

from app.contracts.artifacts import ARTIFACT_CATALOG, PER_STEP_PATTERNS, producer_of, spec_for
from app.contracts.modules import BINDING_RULE_IDS, MODULE_IDS, MODULES, RULE_OWNERS
from app.contracts.steps import STEP_SPEC_BY_ID, STEP_SPECS
from app.domain.models.common import BinaryArtifact
from app.domain.models.findings import FindingList
from app.domain.models.metrics import MetricTable
from app.pipeline.language import LanguageRegistry
from app.pipeline.registry import RegistryError, StepRegistry, register_step
from app.pipeline.rules import load_rule_catalog
from app.pipeline.step import PipelineStep, StepResult
from app.pipeline.stubs import FixtureSource, filename_to_key
from app.steps import MODULE_PACKAGES, all_language_plugins, all_steps
from tests.fixtures.build_artifacts import expected_keys
from tests.support import BACKEND_DIR, FIXTURE_ARTIFACTS, FIXTURE_SETS, RULES_DIR

CATALOG = load_rule_catalog(RULES_DIR)


def test_every_step_module_and_package_exists() -> None:
    for spec in STEP_SPECS:
        assert spec.module_id in MODULE_IDS, spec.id
    packages = {m.package for m in MODULES if m.package and m.package.startswith("app.steps.")}
    assert set(MODULE_PACKAGES) == packages
    for package in MODULE_PACKAGES:
        module = importlib.import_module(package)
        assert isinstance(module.STEPS, tuple)
        assert (
            Path(module.__file__).parent / ("MODULE.md" if package != "app.steps.core" else "__init__.py")
        ).exists()


def test_real_steps_match_their_declaration_and_plans_validate() -> None:
    steps = all_steps()
    assert {s.id for s in steps} >= {
        "parse.syntax",
        "parse.imports",
        "analyze.findings",
        "explain.metrics_export",
    }
    source = FixtureSource(FIXTURE_ARTIFACTS, "layered-java")
    registry = StepRegistry(
        steps, stub_source=source, system_stub_source=FixtureSource(FIXTURE_ARTIFACTS, "fullstack-system")
    )
    for kind in ("repo", "system"):
        plan = registry.plan(kind)  # raises on missing producers, ordering violations or cycles
        assert not plan.missing
        stages = [int(s.spec.stage) for s in plan.steps]
        assert stages == sorted(stages)
    plugins = all_language_plugins()
    languages = LanguageRegistry(plugins)
    assert {plugin.id for plugin in languages.plugins} == {plugin.id for plugin in plugins}
    assert len(languages.versions()) == len(plugins)
    assert all(plugin.id and plugin.version and plugin.extensions for plugin in plugins)


def test_registry_rejects_wrong_declarations() -> None:
    class Wrong(PipelineStep):
        id = "analyze.cycles"
        module_id = "be-12"
        stage = STEP_SPEC_BY_ID["analyze.cycles"].stage
        scope = STEP_SPEC_BY_ID["analyze.cycles"].scope
        version = "1"
        provides = STEP_SPEC_BY_ID["analyze.cycles"].provides

        def run(self, ctx: object, params: object) -> StepResult:  # type: ignore[override]
            return StepResult()

    with pytest.raises(RegistryError, match="module_id"):
        register_step(Wrong)

    class Unknown(Wrong):
        id = "analyze.not_declared"

    with pytest.raises(RegistryError, match="CCR"):
        register_step(Unknown)


def test_catalog_types_and_producers() -> None:
    for key, spec in ARTIFACT_CATALOG.items():
        if key in PER_STEP_PATTERNS:
            continue
        assert spec.producer or spec.system_producer, key
        for producer in filter(None, (spec.producer, spec.system_producer)):
            assert key in STEP_SPEC_BY_ID[producer].provides
    assert producer_of("findings/analyze.cycles", "repo") == "analyze.cycles"
    assert spec_for("view.graph.dir.module:order").key == "view.graph.*"
    with pytest.raises(KeyError):
        spec_for("does.not.exist")


def test_rule_catalog_lints_clean_and_matches_binding_list() -> None:
    assert CATALOG.lint(BINDING_RULE_IDS, RULE_OWNERS) == []
    assert set(CATALOG.rules) == BINDING_RULE_IDS


def test_pipeline_yaml_has_exactly_one_block_per_step() -> None:
    raw = yaml.safe_load((BACKEND_DIR / "pipeline.yaml").read_text(encoding="utf-8"))
    assert set(raw["steps"]) == set(STEP_SPEC_BY_ID)


@pytest.mark.parametrize("fixture_set", FIXTURE_SETS)
def test_fixture_artifacts_are_type_valid_and_complete(fixture_set: str) -> None:
    directory = FIXTURE_ARTIFACTS / fixture_set
    source = FixtureSource(FIXTURE_ARTIFACTS, fixture_set)
    keys = set()
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        key = filename_to_key(path.relative_to(directory).as_posix())
        keys.add(key)
        model = source.load(key, None)
        assert type(model) is spec_for(key).type
        if isinstance(model, FindingList):
            for finding in model.findings:
                assert finding.rule_id in CATALOG.rules
                assert all(f.metric_id in CATALOG.metrics for f in finding.facts), finding.rule_id
        if isinstance(model, MetricTable):
            assert all(r.metric_id in CATALOG.metrics for r in model.rows), key
        if isinstance(model, BinaryArtifact):
            assert model.data
    kind = "system" if fixture_set.endswith("system") else "repo"
    assert expected_keys(kind) <= keys
