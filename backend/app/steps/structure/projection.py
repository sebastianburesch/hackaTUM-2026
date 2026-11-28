"""Dependency projections shared by structural analysis steps."""

from collections import defaultdict
from typing import Literal

from app.domain.algorithms.graph import Edge as Arc
from app.domain.ids import repo_id
from app.domain.models.common import SourceRef
from app.domain.models.facts import Fact
from app.domain.models.graph import CodeGraph, Edge, EdgeKind, EntityKind, ModulePartition
from app.domain.models.metrics import MetricRow, MetricTable
from app.pipeline.step import PipelineStep

DEPENDENCIES = frozenset({EdgeKind.IMPORTS, EdgeKind.REFERENCES})
Level = Literal["file", "module"]


class StructureStep(PipelineStep):
    module_id = "be-11"
    version = "1.0.0"

    def metrics(self, values: dict[tuple[str, str], float | int | None]) -> MetricTable:
        return MetricTable(
            step_id=self.id,
            rows=tuple(
                MetricRow(metric_id=metric, entity_id=entity, value=value)
                for (metric, entity), value in sorted(values.items())
            ),
        )

    def fact(self, metric: str, entity: str, value: int | float | str | bool, label: str) -> Fact:
        return Fact.make(
            metric,
            entity,
            value,
            label,
            SourceRef(step_id=self.id, step_version=self.version, module_id=self.module_id),
        )


class Projection:
    def __init__(self, graph: CodeGraph, modules: ModulePartition | None = None) -> None:
        self.graph = graph
        self.modules = modules
        self.files = {entity.id: entity for entity in graph.entities_of_kind(EntityKind.FILE)}
        self.module_ids = sorted(m.id for m in modules.modules) if modules else []
        self.file_edges = tuple(
            edge
            for edge in graph.edges
            if edge.kind in DEPENDENCIES
            and edge.source in self.files
            and edge.target in self.files
            and edge.weight > 0
        )
        module_nodes = set(self.module_ids)
        self.module_edges = tuple(
            edge
            for edge in graph.edges
            if edge.kind in DEPENDENCIES
            and edge.source in module_nodes
            and edge.target in module_nodes
            and edge.weight > 0
        )
        evidence: dict[tuple[str, str], list[Edge]] = defaultdict(list)
        for edge in (*self.file_edges, *self.module_edges):
            evidence[edge.source, edge.target].append(edge)
        self.evidence = dict(evidence)

    def nodes(self, level: Level, product: bool = False) -> list[str]:
        if not product:
            return sorted(self.files) if level == "file" else self.module_ids
        included = {
            ident
            for ident, entity in self.files.items()
            if (
                entity.attributes.get("role") == "production"
                or ("role" not in entity.attributes and not entity.attributes.get("test"))
            )
        }
        if level == "file":
            return sorted(included)
        return sorted(
            {
                self.modules.assignment[file]
                for file in included
                if self.modules is not None and file in self.modules.assignment
            }
        )

    def arcs(self, level: Level, product: bool = False) -> list[Arc]:
        edges = self.file_edges if level == "file" else self.module_edges
        nodes = set(self.nodes(level, product))
        return [
            (edge.source, edge.target, edge.product_weight if product else edge.weight)
            for edge in edges
            if (not product or edge.product_weight > 0) and edge.source in nodes and edge.target in nodes
        ]

    def cross_share(self) -> float | None:
        if not self.file_edges or self.modules is None:
            return None
        assignment = self.modules.assignment
        return sum(
            edge.weight
            for edge in self.file_edges
            if assignment.get(edge.source) != assignment.get(edge.target)
        ) / sum(edge.weight for edge in self.file_edges)

    def loc(self, files: set[str]) -> int:
        return sum(
            int(self.files[file].attributes.get("code_lines", 0)) for file in files if file in self.files
        )


REPO = repo_id()
