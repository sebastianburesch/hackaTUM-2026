"""Test inventory and summary (BE-17). The word "Coverage" is reserved for imported coverage data
(Abschnitt 2.5); static estimates are called "statisch geschätzte Testreferenzierung"."""

from typing import Literal

from pydantic import AwareDatetime, Field

from app.domain.models.common import Model, NonEmptyStr


class TestFile(Model):
    __test__ = False  # not a pytest test class

    path: NonEmptyStr
    framework: str | None = None
    kind: Literal["unit", "integration", "e2e", "unknown"] = "unknown"
    referenced_files: tuple[str, ...] = ()
    """Production file paths the test references directly (imports, name mapping)."""


class TestInventory(Model):
    """Artifact ``tests.inventory``."""

    __test__ = False  # not a pytest test class

    files: tuple[TestFile, ...]


class ModuleTestStats(Model):
    module_id: NonEmptyStr
    test_lines: int = Field(ge=0)
    production_lines: int = Field(ge=0)
    test_ratio: float | None = None
    static_reference_share: float | None = Field(default=None, ge=0.0, le=1.0)


class ImportedCoverage(Model):
    source: NonEmptyStr
    """E.g. ``codecov``."""
    commit_sha: NonEmptyStr
    commits_behind: int = Field(ge=0)
    line_rate: float = Field(ge=0.0, le=1.0)
    fetched_at: AwareDatetime


class TestSummary(Model):
    """Artifact ``tests.summary``."""

    __test__ = False  # not a pytest test class

    test_lines: int = Field(ge=0)
    production_lines: int = Field(ge=0)
    test_ratio: float | None = None
    test_file_share: float | None = Field(default=None, ge=0.0, le=1.0)
    coevolution: float | None = Field(default=None, ge=0.0, le=1.0)
    static_reference_share: float | None = Field(default=None, ge=0.0, le=1.0)
    static_reference_2hop_share: float | None = Field(default=None, ge=0.0, le=1.0)
    modules: tuple[ModuleTestStats, ...] = ()
    imported_coverage: ImportedCoverage | None = None
