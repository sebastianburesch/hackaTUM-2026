"""Fixed list of all module packages (Abschnitt 12.3). Backbone-owned: modules do NOT change this file.

Each package exports ``STEPS: tuple[type[PipelineStep], ...]`` and – language modules – additionally
``LANGUAGE_PLUGINS: tuple[LanguagePlugin, ...]``. No auto-discovery.
"""

import importlib
from types import ModuleType

from app.contracts.plugins import LanguagePlugin
from app.pipeline.step import PipelineStep

MODULE_PACKAGES = (
    "app.steps.core",
    "app.steps.repository",
    "app.steps.parse_core",
    "app.steps.lang_java",
    "app.steps.lang_typescript",
    "app.steps.lang_python",
    "app.steps.lang_go",
    "app.steps.lang_kotlin",
    "app.steps.dependencies",
    "app.steps.model",
    "app.steps.architecture",
    "app.steps.structure",
    "app.steps.design",
    "app.steps.complexity",
    "app.steps.evolution",
    "app.steps.knowledge",
    "app.steps.quality",
    "app.steps.testing",
    "app.steps.security",
    "app.steps.contracts_flow",
    "app.steps.visualize",
    "app.steps.grading",
    "app.steps.simulation",
    "app.steps.judge",
    "app.steps.explain",
    "app.steps.timeline",
    "app.steps.system",
)


def _load(package: str) -> ModuleType:
    return importlib.import_module(package)


def all_steps() -> tuple[type[PipelineStep], ...]:
    steps: list[type[PipelineStep]] = []
    for package in MODULE_PACKAGES:
        module = _load(package)
        steps.extend(getattr(module, "STEPS"))  # noqa: B009 - explicit contract attribute
    return tuple(steps)


def all_language_plugins() -> tuple[LanguagePlugin, ...]:
    plugins: list[LanguagePlugin] = []
    for package in MODULE_PACKAGES:
        plugins.extend(getattr(_load(package), "LANGUAGE_PLUGINS", ()))
    return tuple(plugins)
