"""Code graph and module partition (Abschnitt 11.2, BE-09)."""

from enum import StrEnum
from functools import cached_property
from typing import Self

from pydantic import Field, model_validator

from app.domain.ids import edge_id
from app.domain.models.common import CodeSpan, Layer, Model, NonEmptyStr


class EntityKind(StrEnum):
    REPO = "repo"
    SUBSYSTEM = "subsystem"
    MODULE = "module"
    DIR = "dir"
    FILE = "file"
    CLASS = "class"
    INTERFACE = "interface"
    FUNCTION = "function"
    METHOD = "method"
    ENDPOINT = "endpoint"
    TOPIC = "topic"
    DEPENDENCY = "dependency"


class Entity(Model):
    id: NonEmptyStr
    kind: EntityKind
    name: NonEmptyStr
    qualified_name: str | None = None
    parent_id: str | None = None
    language: str | None = None
    span: CodeSpan | None = None
    layer: Layer | None = None
    attributes: dict[str, str | int | float | bool] = Field(default_factory=dict)


class EdgeKind(StrEnum):
    CONTAINS = "contains"
    IMPORTS = "imports"
    REFERENCES = "references"
    INHERITS = "inherits"
    CALLS = "calls"
    USES_TYPE = "uses_type"
    CO_CHANGES = "co_changes"
    HTTP = "http"
    MESSAGING = "messaging"
    LIBRARY = "library"
    PROTO = "proto"
    INFRA = "infra"


MAX_EDGE_EVIDENCE = 20


class Edge(Model):
    id: NonEmptyStr
    """``sha256(kind|source|target)[:12]``; use :meth:`Edge.make`."""
    source: NonEmptyStr
    target: NonEmptyStr
    kind: EdgeKind
    weight: float = Field(ge=0.0)
    evidence: tuple[CodeSpan, ...] = ()
    """E.g. the import lines (max. 20, deterministically selected, order defined by BE-09)."""
    product_weight: float = Field(default=0.0, ge=0.0)
    """[CA] Only runtime imports between production files (product projection, BE-09)."""

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        expected = edge_id(self.kind.value, self.source, self.target)
        if self.id != expected:
            raise ValueError(f"edge id {self.id!r} does not match kind/source/target (expected {expected!r})")
        if len(self.evidence) > MAX_EDGE_EVIDENCE:
            raise ValueError(f"at most {MAX_EDGE_EVIDENCE} evidence spans per edge")
        return self

    @classmethod
    def make(
        cls,
        kind: EdgeKind,
        source: str,
        target: str,
        weight: float,
        evidence: tuple[CodeSpan, ...] = (),
        product_weight: float = 0.0,
    ) -> "Edge":
        return cls(
            id=edge_id(kind.value, source, target),
            source=source,
            target=target,
            kind=kind,
            weight=weight,
            evidence=evidence,
            product_weight=product_weight,
        )


class CodeGraph(Model):
    """Hierarchy (sub-system →) module → dir → file → class/function with typed edges.

    Entities and edges are sorted by ID (determinism). Index helpers are computed lazily."""

    entities: tuple[Entity, ...]
    edges: tuple[Edge, ...]

    @model_validator(mode="after")
    def _valid(self) -> Self:
        ids = [e.id for e in self.entities]
        if ids != sorted(ids):
            raise ValueError("entities must be sorted by id")
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate entity ids")
        edge_ids = [e.id for e in self.edges]
        if edge_ids != sorted(edge_ids):
            raise ValueError("edges must be sorted by id")
        if len(set(edge_ids)) != len(edge_ids):
            raise ValueError("duplicate edge ids")
        known = set(ids)
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError(f"edge {edge.id} references unknown entity")
        for entity in self.entities:
            if entity.parent_id is not None and entity.parent_id not in known:
                raise ValueError(f"entity {entity.id} has unknown parent {entity.parent_id}")
        return self

    @cached_property
    def entity_index(self) -> dict[str, Entity]:
        return {e.id: e for e in self.entities}

    @cached_property
    def edge_index(self) -> dict[str, Edge]:
        return {e.id: e for e in self.edges}

    def entities_of_kind(self, kind: EntityKind) -> tuple[Entity, ...]:
        return tuple(e for e in self.entities if e.kind is kind)

    def edges_of_kind(self, *kinds: EdgeKind) -> tuple[Edge, ...]:
        wanted = set(kinds)
        return tuple(e for e in self.edges if e.kind in wanted)

    def children(self, parent_id: str) -> tuple[Entity, ...]:
        return tuple(e for e in self.entities if e.parent_id == parent_id)


class ModuleInfo(Model):
    id: NonEmptyStr
    """``module:<name>`` (system: ``module:<repo>:<name>``)."""
    name: NonEmptyStr
    """Folder-derived label; the LLM label (BE-23) is an overlay, never replaces this."""
    language: str | None = None
    subsystem: str | None = None
    root_paths: tuple[str, ...] = ()
    file_count: int = Field(ge=0)
    code_lines: int = Field(ge=0)
    feature_group: str | None = None
    """Same feature across stacks (e.g. ``exercise`` in server and client)."""


class MisplacedCandidate(Model):
    """[Kandidat] File whose edges mostly go to another module (BE-09/BE-11, D3)."""

    file_id: NonEmptyStr
    current_module: NonEmptyStr
    suggested_module: NonEmptyStr
    edge_share: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)


class ModulePartition(Model):
    modules: tuple[ModuleInfo, ...]
    assignment: dict[str, str]
    """``file:<path>`` → ``module:<name>``."""
    modularity_q: float | None = None
    ami: float | None = None
    nmi: float | None = None
    clusters: dict[str, int] = Field(default_factory=dict)
    """``file:<path>`` → Louvain cluster index (seeded)."""
    misplaced: tuple[MisplacedCandidate, ...] = ()
    partition_reason: str
    depth: int | None = None

    @model_validator(mode="after")
    def _valid(self) -> Self:
        ids = [m.id for m in self.modules]
        if ids != sorted(ids) or len(set(ids)) != len(ids):
            raise ValueError("modules must be unique and sorted by id")
        known = set(ids)
        unknown = {m for m in self.assignment.values() if m not in known}
        if unknown:
            raise ValueError(f"assignment references unknown modules: {sorted(unknown)}")
        return self
