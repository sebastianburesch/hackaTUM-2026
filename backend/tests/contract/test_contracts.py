"""Contract tests (Abschnitt 18.3): registry, artifact types, producer uniqueness, rule catalog lint,
fixture validity, pipeline.yaml overrides, module packages."""

import importlib

import pytest

from app.contracts.artifacts import ARTIFACT_CATALOG, PER_STEP_PATTERNS, spec_for
from app.contracts.modules import RULE_OWNERS
from app.domain.models.common import BinaryArtifact
from app.domain.models.findings import FindingList
from app.domain.models.metrics import MetricTable
from app.pipeline.config import load_pipeline_config
from app.pipeline.language import LanguageRegistry
from app.pipeline.registry import RegistryError, StepRegistry, register_step
from app.pipeline.rules import load_rule_catalog
from app.pipeline.step import PipelineStep, StepResult
from app.steps import MODULE_PACKAGES, all_language_plugins, all_steps
from tests.fixtures.artifact_source import FixtureSource, filename_to_key
from tests.fixtures.build_artifacts import expected_keys
from tests.support import BACKEND_DIR, FIXTURE_ARTIFACTS, FIXTURE_SETS, RULES_DIR

CATALOG = load_rule_catalog(RULES_DIR)


def test_every_module_package_exports_its_steps_and_owns_its_rules() -> None:
    for package in MODULE_PACKAGES:
        module = importlib.import_module(package)
        assert isinstance(module.STEPS, tuple)
        assert all(step.__module__.startswith(package) for step in module.STEPS), package
    step_modules = {step.module_id for step in all_steps()}
    assert set(RULE_OWNERS.values()) <= step_modules


def test_real_steps_match_their_declaration_and_plans_validate() -> None:
    steps = all_steps()
    assert {s.id for s in steps} >= {
        "parse.syntax",
        "parse.imports",
        "analyze.findings",
    }
    registry = StepRegistry(steps)
    for kind in ("repo", "system"):
        plan = registry.plan(kind)  # raises on missing producers, bad order or cycles
        stages = [int(s.step.stage) for s in plan.steps]
        assert stages == sorted(stages)
    plugins = all_language_plugins()
    languages = LanguageRegistry(plugins)
    assert {plugin.id for plugin in languages.plugins} == {plugin.id for plugin in plugins}
    assert len(languages.versions()) == len(plugins)
    assert all(plugin.id and plugin.version and plugin.extensions for plugin in plugins)


def test_registry_rejects_wrong_declarations() -> None:
    cycles = next(step for step in all_steps() if step.id == "analyze.cycles")

    class Foreign(PipelineStep):
        id = "analyze.not_cycles"
        module_id = "be-11"
        stage = cycles.stage
        scope = cycles.scope
        version = "1"
        provides = ("findings/analyze.cycles",)

        def run(self, ctx: object, params: object) -> StepResult:  # type: ignore[override]
            return StepResult()

    with pytest.raises(RegistryError, match="may only be provided by step"):
        register_step(Foreign)

    class Unknown(Foreign):
        provides = ("does.not.exist",)

    with pytest.raises(RegistryError, match="not in ARTIFACT_TYPES"):
        register_step(Unknown)

    class Twin(Foreign):
        provides = ("model.graph",)

    with pytest.raises(RegistryError, match="more than one producer"):
        StepRegistry([*all_steps(), register_step(Twin)])


def test_catalog_types_and_producers() -> None:
    registry = StepRegistry(all_steps())
    by_id = {step.id: step for step in registry.steps}
    for key in ARTIFACT_CATALOG:
        if key in PER_STEP_PATTERNS:
            continue
        producers = []
        for kind in ("repo", "system"):
            try:
                producers.append(registry.producer_of(key, kind))
            except KeyError:
                continue
        assert producers, key
        for producer in producers:
            assert key in by_id[producer].provides
    assert registry.producer_of("findings/analyze.cycles", "repo") == "analyze.cycles"
    assert registry.producer_of("model.graph", "system") == "model.graph"
    assert spec_for("view.graph.dir.module:order").key == "view.graph.*"
    with pytest.raises(KeyError):
        spec_for("does.not.exist")


def test_rule_catalog_lints_clean_and_matches_binding_list() -> None:
    binding_rule_ids = frozenset(RULE_OWNERS)
    assert CATALOG.lint(binding_rule_ids, RULE_OWNERS) == []
    assert set(CATALOG.rules) == binding_rule_ids


def test_pipeline_yaml_overrides_only_real_steps_with_valid_params() -> None:
    config = load_pipeline_config(BACKEND_DIR / "pipeline.yaml")
    by_id = {step.id: step for step in all_steps()}
    assert set(config.steps) <= set(by_id)
    for step_id in config.steps:
        by_id[step_id].Params.model_validate(config.step_params(step_id))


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
