"""Stage-2 artifacts besides ``SyntaxFile``: LOC, function complexity, universal analysis, import
resolution and coverage (Abschnitt 13.3, 14.1)."""

from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, model_validator

from app.domain.models.common import CodeSpan, LineSpan, Model, NonEmptyStr, Tier

# --- metrics.loc (BE-02 parse.loc) ------------------------------------------------------------------------


class LocEntry(Model):
    path: NonEmptyStr
    language: NonEmptyStr
    code: int = Field(ge=0)
    comment: int = Field(ge=0)
    blank: int = Field(ge=0)


class LocTable(Model):
    files: tuple[LocEntry, ...]
    tool: str = "scc"
    tool_version: str | None = None

    @model_validator(mode="after")
    def _sorted(self) -> Self:
        paths = [f.path for f in self.files]
        if paths != sorted(paths) or len(set(paths)) != len(paths):
            raise ValueError("LocTable.files must be unique and sorted by path")
        return self

    def code_lines(self) -> dict[str, int]:
        return {f.path: f.code for f in self.files}


# --- complexity.functions (BE-02 parse.complexity) --------------------------------------------------------


class FunctionComplexity(Model):
    path: NonEmptyStr
    name: NonEmptyStr
    long_name: str
    span: LineSpan
    ccn: int = Field(ge=1)
    nloc: int = Field(ge=0)
    tokens: int = Field(ge=0)
    parameters: int = Field(ge=0)
    max_nesting: int | None = Field(default=None, ge=0)


class FunctionComplexityTable(Model):
    functions: tuple[FunctionComplexity, ...]
    tool: str = "lizard"
    tool_version: str | None = None


# --- universal.files (BE-02 parse.universal) --------------------------------------------------------------


class StyleFingerprint(Model):
    """Per-file style fingerprint [POC: ``style.py``]. ``None`` = not enough evidence for the dimension."""

    indent: Literal["tabs", "spaces", "mixed"] | None = None
    indent_width: Literal[2, 4, 8, "other"] | None = None
    line_endings: Literal["lf", "crlf", "mixed"] | None = None
    long_line_share: float | None = Field(default=None, ge=0.0, le=1.0)
    """Share of lines > 120 characters."""
    trailing_whitespace_share: float | None = Field(default=None, ge=0.0, le=1.0)
    quotes: Literal["single", "double", "mixed"] | None = None
    semicolons: Literal["always", "never", "mixed"] | None = None
    brace_style: Literal["same_line", "next_line"] | None = None
    naming_violation_share: float | None = Field(default=None, ge=0.0, le=1.0)


class UniversalFunction(Model):
    name: str
    span: LineSpan
    minhash: tuple[int, ...] = ()
    """MinHash signature over token shingles (``domain/algorithms/similarity.py``)."""


class UniversalFile(Model):
    path: NonEmptyStr
    language: NonEmptyStr
    indent_complexity_sum: int = Field(ge=0)
    indent_complexity_max: int = Field(ge=0)
    nesting_max: int = Field(ge=0)
    style: StyleFingerprint
    functions: tuple[UniversalFunction, ...] = ()


class UniversalIndex(Model):
    files: tuple[UniversalFile, ...]
    minhash_permutations: int = Field(default=0, ge=0)
    shingle_size: int = Field(default=0, ge=0)


# --- deps.internal / deps.external_usage / coverage.imports (Backbone parse.imports) ----------------------


class ResolutionStatus(StrEnum):
    """[CA] Status of an import resolution (Abschnitt 13.3)."""

    RESOLVED = "resolved"
    UNRESOLVED_LOCAL = "unresolved_local"
    """Looks local (relative, known package, configured alias), target missing."""
    UNRESOLVED_ASSET = "unresolved_asset"
    """Local non-code: .css, .scss, .html, .json, .svg, images, .md, .wasm."""
    AMBIGUOUS = "ambiguous"
    """Several equivalent targets (e.g. same FQN in two production files) → no edge."""
    EXTERNAL = "external"
    """Package outside the repo or unsupported pattern."""


ResolveKind = Literal["import", "reference", "require", "dynamic", "reexport", "same_package"]


class ResolvedImport(Model):
    source: NonEmptyStr
    """Importing file path."""
    target: str | None = None
    """File or directory (Go package) inside the repo; ``None`` = external/unknown."""
    target_kind: Literal["file", "dir"] | None = None
    external: str | None = None
    """Normalized external specifier (package name, module path)."""
    ecosystem: str | None = None
    """For external imports: ``npm``, ``maven``, ``pypi``, ``go``, … (consumed by BE-18, BE-08)."""
    span: CodeSpan
    weight: float = Field(default=1.0, gt=0.0)
    """Fractional for wildcard imports."""
    kind: ResolveKind
    type_only: bool = False
    status: ResolutionStatus
    method: str | None = None
    """E.g. ``relative``, ``tsconfig_paths``, ``base_url``, ``workspace``, ``jvm_fqn``, ``python_package``,
    ``go_module``."""
    language: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.status is ResolutionStatus.RESOLVED and (self.target is None or self.target_kind is None):
            raise ValueError("resolved imports need target and target_kind")
        if self.status is not ResolutionStatus.RESOLVED and self.target is not None:
            raise ValueError("only resolved imports may have a target")
        return self


class DependencyEdges(Model):
    """Artifact ``deps.internal``: all resolved file-level imports, sorted (source, span, target)."""

    imports: tuple[ResolvedImport, ...]


class ExternalPackageUsage(Model):
    ecosystem: NonEmptyStr
    name: NonEmptyStr
    importers: tuple[CodeSpan, ...]
    type_only_share: float = Field(default=0.0, ge=0.0, le=1.0)


class ExternalUsage(Model):
    """Artifact ``deps.external_usage``: which external packages are imported where (BE-18 reachability)."""

    packages: tuple[ExternalPackageUsage, ...]


class ImportCoverageRow(Model):
    language: NonEmptyStr
    root: str
    """Directory root (source root or top-level directory)."""
    status_counts: dict[ResolutionStatus, int]
    method_counts: dict[str, int] = Field(default_factory=dict)
    type_only: int = Field(default=0, ge=0)
    omitted_imports: int = Field(default=0, ge=0)
    syntax_error_files: int = Field(default=0, ge=0)

    @property
    def resolution_rate(self) -> float | None:
        return resolution_rate(self.status_counts)


def resolution_rate(status_counts: dict[ResolutionStatus, int]) -> float | None:
    """resolved / (resolved + unresolved_local + ambiguous); external and assets are not in the
    denominator. ``None`` if the denominator is 0 (Abschnitt 2.5: null is not 0)."""
    resolved = status_counts.get(ResolutionStatus.RESOLVED, 0)
    denominator = (
        resolved
        + status_counts.get(ResolutionStatus.UNRESOLVED_LOCAL, 0)
        + status_counts.get(ResolutionStatus.AMBIGUOUS, 0)
    )
    return None if denominator == 0 else resolved / denominator


class ImportCoverage(Model):
    rows: tuple[ImportCoverageRow, ...]
    resolution_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    languages_without_resolver: tuple[str, ...] = ()


# --- coverage.parse (Backbone parse.syntax) ---------------------------------------------------------------


class TierCoverage(Model):
    language: NonEmptyStr
    tier: Tier
    files: int = Field(ge=0)
    code_lines: int | None = Field(default=None, ge=0)
    """``None`` if ``metrics.loc`` was not available to ``parse.syntax``."""


class ParseCoverage(Model):
    rows: tuple[TierCoverage, ...]
    syntax_error_files: tuple[str, ...] = ()
    skipped_too_large: tuple[str, ...] = ()
    failed_files: tuple[str, ...] = ()
    """Files whose plugin raised; they fall back to tier ``universal``.

    Note: blob-cache hit rates are run metadata (``step_runs.message``), never artifact content, because
    artifacts must be byte-identical across runs (Abschnitt 9)."""
