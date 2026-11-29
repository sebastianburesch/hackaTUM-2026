"""The ``SyntaxFile`` contract between language plugins (producers) and analysis modules (consumers)
(Abschnitt 11.4). The most important contract of stage 2.

A ``SyntaxFile`` is *blob-pure*: it depends only on the bytes of one blob (and the plugin version), so it can
be cached per blob and parsed in ``parse_blobs`` fan-out jobs. Therefore all positions are ``LineSpan``
(no commit SHA). ``path``, ``is_test`` and ``is_generated`` are stamped by ``parse.syntax`` from the inventory.
Empty fields mean "not determined", not "not present": ``capabilities`` states which fields are valid.
"""

from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, model_validator

from app.domain.models.common import LineSpan, Model, NonEmptyStr, Tier
from app.domain.models.contracts import Endpoint, HttpCall, MessageRef


class Capability(StrEnum):
    TYPES = "types"
    FUNCTIONS = "functions"
    FIELDS = "fields"
    FIELD_ACCESS = "field_access"
    CALLS = "calls"
    IMPORTS = "imports"
    TYPE_REFS = "type_refs"
    ANNOTATIONS = "annotations"
    IDENTIFIERS = "identifiers"
    COMMENTS = "comments"
    COGNITIVE = "cognitive"
    ENDPOINTS = "endpoints"
    HTTP_CALLS = "http_calls"
    MESSAGES = "messages"
    SIGNATURES = "signatures"


class IdentKind(StrEnum):
    CLASS = "class"
    METHOD = "method"
    VARIABLE = "variable"
    CONSTANT = "constant"
    FILE = "file"


class TypeKind(StrEnum):
    CLASS = "class"
    INTERFACE = "interface"
    ENUM = "enum"
    RECORD = "record"
    ANNOTATION = "annotation"
    STRUCT = "struct"
    TRAIT = "trait"
    OBJECT = "object"


class TypeDecl(Model):
    name: NonEmptyStr
    qualified_name: NonEmptyStr
    kind: TypeKind
    span: LineSpan
    is_abstract: bool = False
    superclass: str | None = None
    interfaces: tuple[str, ...] = ()
    annotations: tuple[str, ...] = ()
    """Annotation/decorator names without ``@`` (e.g. ``RestController``, ``Entity``, ``Injectable``)."""
    is_public: bool = True


class FunctionDecl(Model):
    name: NonEmptyStr
    owner_type: str | None = None
    """Qualified name of the declaring type, ``None`` for free functions."""
    signature: str
    parameter_types: tuple[str, ...] = ()
    return_type: str | None = None
    span: LineSpan
    cognitive: int | None = Field(default=None, ge=0)
    """Cognitive Complexity (Campbell 2018) via ``domain/algorithms/cognitive.py``."""
    nesting_depth: int | None = Field(default=None, ge=0)
    field_accesses: tuple[str, ...] = ()
    intra_calls: tuple[str, ...] = ()
    """Calls of methods of the same type (for LCOM4)."""
    foreign_calls: tuple[str, ...] = ()
    """Calls on foreign objects (ATFD approximation)."""
    annotations: tuple[str, ...] = ()
    is_constructor: bool = False
    is_accessor: bool = False
    is_public: bool = True
    is_static: bool = False


class FieldDecl(Model):
    name: NonEmptyStr
    owner_type: str | None = None
    type_name: str | None = None
    span: LineSpan
    annotations: tuple[str, ...] = ()
    is_static: bool = False


ImportKind = Literal["static", "wildcard", "dynamic", "require", "reexport", "standard"]


class ImportRef(Model):
    raw: str
    """Raw text of the import statement (single line, trimmed)."""
    specifier: NonEmptyStr
    """What is imported (``a.b.C``, ``./x``, ``@scope/pkg``, ``github.com/x/y``)."""
    span: LineSpan
    kind: ImportKind = "standard"
    type_only: bool = False
    """[CA] Erased at runtime (TS ``import type``, type-position ``import()``, all imports in ``.d.ts``)."""
    names: tuple[str, ...] = ()
    """Imported names, if determinable (``{A, B}``, ``from x import y``)."""


class SignatureRef(Model):
    """Public method signature (for D5 Entity-Leak)."""

    owner_type: str | None = None
    name: NonEmptyStr
    parameter_types: tuple[str, ...] = ()
    return_type: str | None = None
    span: LineSpan
    is_endpoint: bool = False


class SyntaxFile(Model):
    path: NonEmptyStr
    blob: NonEmptyStr
    language: NonEmptyStr
    tier: Tier
    plugin_id: str | None = None
    """``None`` for tier ``universal`` (no plugin)."""
    plugin_version: str | None = None
    capabilities: frozenset[Capability] = frozenset()
    package: str | None = None
    types: tuple[TypeDecl, ...] = ()
    functions: tuple[FunctionDecl, ...] = ()
    fields: tuple[FieldDecl, ...] = ()
    imports: tuple[ImportRef, ...] = ()
    omitted_imports: int = Field(default=0, ge=0)
    """[CA] Computed specifiers (``require(name)``, ``import(`./${p}`)``): not resolvable, counted for coverage."""
    type_refs: tuple[str, ...] = ()
    """Used type identifiers, sorted and unique."""
    identifiers: dict[IdentKind, tuple[str, ...]] = Field(default_factory=dict)
    comments: tuple[LineSpan, ...] = ()
    endpoints: tuple[Endpoint, ...] = ()
    http_calls: tuple[HttpCall, ...] = ()
    messages: tuple[MessageRef, ...] = ()
    signatures: tuple[SignatureRef, ...] = ()
    raw_facts: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    """Plugin-specific raw facts for other modules, keyed ``<topic>`` (e.g. BE-04 ``rxjs_unmanaged_subscriptions``
    → line numbers as strings). Keys are documented in the producing module's ``docs/modules/<id>.md``."""
    is_generated: bool = False
    is_test: bool = False
    has_syntax_errors: bool = False
    """[CA] ERROR nodes in the tree; lowers the confidence of derived edges and findings."""

    @model_validator(mode="after")
    def _sorted_type_refs(self) -> Self:
        if list(self.type_refs) != sorted(set(self.type_refs)):
            raise ValueError("type_refs must be sorted and unique")
        if self.tier is not Tier.UNIVERSAL and not self.plugin_id:
            raise ValueError("broad/precise SyntaxFiles must name their plugin")
        return self

    def has(self, capability: Capability) -> bool:
        return capability in self.capabilities


class SyntaxIndex(Model):
    """Artifact ``syntax.files``: one ``SyntaxFile`` per ``source``/``test`` file, sorted by path."""

    files: tuple[SyntaxFile, ...]

    @model_validator(mode="after")
    def _sorted(self) -> Self:
        paths = [f.path for f in self.files]
        if paths != sorted(paths) or len(set(paths)) != len(paths):
            raise ValueError("SyntaxIndex.files must be unique and sorted by path")
        return self

    def by_path(self) -> dict[str, SyntaxFile]:
        return {f.path: f for f in self.files}
