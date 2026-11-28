"""File inventory and repository profile (Abschnitt 11.5, BE-01)."""

from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, model_validator

from app.domain.models.common import Model, NonEmptyStr, Tier


class FileClass(StrEnum):
    SOURCE = "source"
    TEST = "test"
    GENERATED = "generated"
    VENDORED = "vendored"
    DOCS = "docs"
    CONFIG = "config"
    ASSET = "asset"
    BINARY = "binary"


class SourceRole(StrEnum):
    """[CA] Within ``source``: production vs. tooling vs. example code (``rules/filters/non_production.yaml``)."""

    PRODUCTION = "production"
    TOOLING = "tooling"
    EXAMPLE = "example"


ANALYZED_CLASSES = frozenset({FileClass.SOURCE, FileClass.TEST})
"""All later steps analyze only ``source`` and ``test`` unless a step explicitly says otherwise."""


class InventoryFile(Model):
    path: NonEmptyStr
    blob: NonEmptyStr
    size: int = Field(ge=0)
    file_class: FileClass
    language: str | None = None
    tier: Tier | None = None
    """Best tier available from the ``LanguageRegistry``; ``None`` for non-source files."""
    role: SourceRole | None = None
    """Only for ``source`` files."""
    too_large: bool = False
    """Larger than ``parse.max_file_bytes``: counted, not parsed."""
    reasons: tuple[str, ...] = ()
    """Why the class was chosen (e.g. ``linguist-generated``, ``marker:@generated``, ``minified``)."""

    @property
    def is_analyzed(self) -> bool:
        return self.file_class in ANALYZED_CLASSES and not self.too_large


class FileInventory(Model):
    """Artifact ``inventory.files``, sorted by path."""

    files: tuple[InventoryFile, ...]

    @model_validator(mode="after")
    def _sorted(self) -> Self:
        paths = [f.path for f in self.files]
        if paths != sorted(paths) or len(set(paths)) != len(paths):
            raise ValueError("FileInventory.files must be unique and sorted by path")
        return self

    def analyzed(self) -> tuple[InventoryFile, ...]:
        return tuple(f for f in self.files if f.is_analyzed)

    def by_path(self) -> dict[str, InventoryFile]:
        return {f.path: f for f in self.files}


class LanguageShare(Model):
    language: NonEmptyStr
    files: int = Field(ge=0)
    code_lines: int = Field(ge=0)
    share: float = Field(ge=0.0, le=1.0)


class DeclaredStandard(Model):
    tool: NonEmptyStr
    """``editorconfig``, ``checkstyle``, ``pmd``, ``ruff``, ``flake8``, ``pylint``, ``eslint``, ``prettier``,
    ``biome``, ``golangci``, …"""
    path: NonEmptyStr
    readable_without_execution: bool
    """``False`` for script configs (``eslint.config.js``): reported as present, never evaluated (2.1)."""


class Subsystem(Model):
    name: NonEmptyStr
    root: NonEmptyStr
    language: NonEmptyStr


RepoType = Literal["app", "library", "monorepo", "infra", "mixed"]


class RepoProfile(Model):
    """Artifact ``repo.profile``."""

    repo_type: RepoType
    languages: tuple[LanguageShare, ...]
    build_systems: tuple[str, ...] = ()
    ci_files: tuple[str, ...] = ()
    declared_standards: tuple[DeclaredStandard, ...] = ()
    test_frameworks: tuple[str, ...] = ()
    subsystems: tuple[Subsystem, ...] = ()
    manifests: tuple[str, ...] = ()
    has_lockfiles: bool = False
    frameworks: tuple[str, ...] = ()
    """Detected frameworks from manifests (e.g. ``spring``, ``angular``, ``fastapi``) — used for relevance filters."""

    def has_language(self, language: str) -> bool:
        return any(entry.language == language and entry.files > 0 for entry in self.languages)

    @property
    def weights_profile(self) -> str:
        """Grading weights profile (``pipeline.yaml`` ``grading.weights``)."""
        return "library" if self.repo_type == "library" else "app"
