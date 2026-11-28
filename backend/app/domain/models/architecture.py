"""Recognized architecture (Abschnitt 11.5, BE-10)."""

from typing import Literal

from pydantic import Field

from app.domain.models.common import Layer, Model, NonEmptyStr

ArchitectureStyle = Literal[
    "layered", "hexagonal", "clean", "feature_sliced", "mvc", "modular_monorepo", "derived"
]
"""``derived`` = no template fits; layering derived via minimum feedback arc set."""


class StyleCandidate(Model):
    style: ArchitectureStyle
    fit: float = Field(ge=0.0, le=1.0)
    """``fit = conformance · sqrt(coverage)`` (project decision, BE-10)."""
    conformance: float = Field(ge=0.0, le=1.0)
    coverage: float = Field(ge=0.0, le=1.0)


class ModuleRole(Model):
    module_id: NonEmptyStr
    role: NonEmptyStr
    """Template role (e.g. ``presentation``, ``domain``, ``feature``, ``shared``, ``adapter``)."""


class LayerRule(Model):
    source: NonEmptyStr
    target: NonEmptyStr
    allowed: bool
    origin: Literal["template", "explicit", "project", "derived"]
    """``explicit`` = read from the repo (import-linter, dependency-cruiser JSON); ``project`` = settings."""


class ModuleApi(Model):
    module_id: NonEmptyStr
    api_paths: tuple[str, ...]
    api_share: float = Field(ge=0.0, le=1.0)
    """Share of foreign accesses that go through the API (convention at ≥ ``API_MIN_SHARE``)."""


class DerivedLayer(Model):
    module_id: NonEmptyStr
    level: int = Field(ge=0)


class ArchitectureModel(Model):
    """Artifact ``model.architecture``."""

    style: ArchitectureStyle
    confidence: float = Field(ge=0.0, le=1.0)
    alternatives: tuple[StyleCandidate, ...] = ()
    """Top-3 alternatives with their values."""
    roles: tuple[ModuleRole, ...] = ()
    file_layers: dict[str, Layer] = Field(default_factory=dict)
    """``file:<path>`` → layer (only files with a layer)."""
    layer_order: tuple[Layer, ...] = ()
    """Top → bottom; allowed direction is downwards."""
    rules: tuple[LayerRule, ...] = ()
    rule_source: Literal["template", "explicit", "project", "derived"]
    explicit_configs: tuple[str, ...] = ()
    """Detected rule configs (also ones we must not execute, e.g. ``.dependency-cruiser.js``: present only)."""
    module_apis: tuple[ModuleApi, ...] = ()
    derived_layers: tuple[DerivedLayer, ...] = ()
    against_dominant_direction: tuple[str, ...] = ()
    """Edge IDs removed by the FAS in the derived layering."""
