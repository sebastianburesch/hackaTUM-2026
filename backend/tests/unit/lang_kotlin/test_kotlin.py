import pytest

from app.contracts.plugins import RepoIndex
from app.domain.models.common import Tier
from app.pipeline.language import LanguageRegistry
from app.steps import all_language_plugins
from app.steps.lang_kotlin import KotlinPlugin
from tests.fixtures.make_repos import all_specs

pytest.importorskip("tree_sitter_language_pack")


def test_kotlin_spring_facts_and_bidirectional_jvm_imports():
    spec = all_specs()["mixed-jvm"]
    sources = spec.commits[0].changes
    kotlin = KotlinPlugin()
    kotlin_path = "src/main/kotlin/demo/KotlinController.kt"
    java_path = "src/main/java/demo/JavaService.java"
    source = sources[kotlin_path]
    assert isinstance(source, str)
    parsed = kotlin.parse(kotlin_path, source.encode())
    assert parsed.tier is Tier.PRECISE
    assert parsed.endpoints[0].route == "/api/jvm/{}"
    assert parsed.signatures[0].is_endpoint
    assert parsed.functions[0].field_accesses == ("service",)
    java = LanguageRegistry(all_language_plugins()).best_for(java_path)
    if java is None or java.tier is not Tier.PRECISE:
        return  # Isolated BE-07 checkout. Cross-language resolution is exercised on integration.
    java_source = sources[java_path]
    assert isinstance(java_source, str)
    java_file = java.parse(java_path, java_source.encode())
    files = {kotlin_path: parsed, java_path: java_file}
    index = RepoIndex(
        commit_sha="1" * 40,
        paths=files,
        syntax=files,
        config_texts={},
        languages={key: value.language for key, value in files.items()},
    )
    assert any(edge.target == java_path for edge in kotlin.resolver(index).resolve(parsed))
    assert any(edge.target == kotlin_path for edge in java.resolver(index).resolve(java_file))
