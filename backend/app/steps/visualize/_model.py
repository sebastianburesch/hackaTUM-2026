"""Graph projection shared by the BE-20 steps: containment hierarchy, file-level dependency edges lifted from
symbols, aggregation to dir/module level and the edge classes ``normal | cycle | violation | contract``."""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from app.domain.algorithms.graph import cyclic_components
from app.domain.ids import edge_id
from app.domain.models.architecture import ArchitectureModel
from app.domain.models.common import Layer
from app.domain.models.contracts import ContractIndex
from app.domain.models.graph import CodeGraph, EdgeKind, Entity, EntityKind, ModulePartition

STRUCTURAL = frozenset(
    {EdgeKind.IMPORTS, EdgeKind.REFERENCES, EdgeKind.INHERITS, EdgeKind.CALLS, EdgeKind.USES_TYPE}
)
CONTRACT = frozenset({EdgeKind.HTTP, EdgeKind.MESSAGING, EdgeKind.PROTO, EdgeKind.LIBRARY, EdgeKind.INFRA})


@dataclass
class AggEdge:
    source: str
    target: str
    weight: float = 0.0
    product_weight: float = 0.0
    contract: bool = False
    violation: bool = False
    ids: set[str] = field(default_factory=set)
    """IDs of the underlying graph edges at this level (an existing edge ID is reused when unique)."""

    def edge_id(self, kind: str) -> str:
        return next(iter(self.ids)) if len(self.ids) == 1 else edge_id(kind, self.source, self.target)


@dataclass
class Projection:
    graph: CodeGraph
    partition: ModulePartition
    architecture: ArchitectureModel | None
    loc: dict[str, int]
    """file entity ID → code lines."""
    entities: dict[str, Entity] = field(init=False)
    children: dict[str, list[str]] = field(init=False)
    file_edges: dict[tuple[str, str], AggEdge] = field(init=False)
    module_edges: dict[tuple[str, str], AggEdge] = field(init=False)

    def __post_init__(self) -> None:
        self.entities = {e.id: e for e in self.graph.entities}
        self.children = defaultdict(list)
        for edge in self.graph.edges:
            if edge.kind is EdgeKind.CONTAINS:
                self.children[edge.source].append(edge.target)
        for kids in self.children.values():
            kids.sort()
        self.file_edges = self._file_edges()
        self.module_edges = self._module_edges()

    # --- hierarchy -------------------------------------------------------------------------------------------
    def kids(self, entity_id: str, kind: EntityKind) -> list[str]:
        return [
            c
            for c in self.children.get(entity_id, ())
            if c in self.entities and self.entities[c].kind is kind
        ]

    def roots(self) -> list[str]:
        return sorted(
            e.id
            for e in self.graph.entities
            if e.kind is EntityKind.REPO and self.kids(e.id, EntityKind.MODULE)
        )

    def files_below(self, entity_id: str) -> list[str]:
        stack, found = [entity_id], []
        while stack:
            node = stack.pop()
            for child in self.children.get(node, ()):
                kind = self.entities[child].kind if child in self.entities else None
                if kind is EntityKind.FILE:
                    found.append(child)
                elif kind in (EntityKind.MODULE, EntityKind.DIR, EntityKind.SUBSYSTEM, EntityKind.REPO):
                    stack.append(child)
        return sorted(set(found))

    def size(self, entity_id: str) -> int:
        entity = self.entities.get(entity_id)
        if entity is not None and entity.kind is EntityKind.FILE:
            return self.loc.get(entity_id, int(entity.attributes.get("code_lines", 0) or 0))
        return sum(self.size(f) for f in self.files_below(entity_id))

    def label(self, entity_id: str) -> str:
        entity = self.entities.get(entity_id)
        return entity.name if entity else entity_id.split(":", 1)[-1]

    def file_of(self, entity_id: str) -> str | None:
        current: str | None = entity_id
        for _ in range(16):
            entity = self.entities.get(current) if current else None
            if entity is None:
                return None
            if entity.kind is EntityKind.FILE:
                return entity.id
            current = entity.parent_id
        return None

    def dir_of(self, file_entity: str) -> str | None:
        entity = self.entities.get(file_entity)
        return entity.parent_id if entity else None

    # --- layers ----------------------------------------------------------------------------------------------
    def layer_of_file(self, file_entity: str) -> Layer | None:
        if self.architecture is not None and file_entity in self.architecture.file_layers:
            return self.architecture.file_layers[file_entity]
        entity = self.entities.get(file_entity)
        return entity.layer if entity else None

    def dominant_layer(self, entity_id: str) -> Layer | None:
        counts = Counter(
            layer for f in self.files_below(entity_id) if (layer := self.layer_of_file(f)) is not None
        )
        return min(counts, key=lambda layer: (-counts[layer], layer.value)) if counts else None

    def layer_rank(self, layer: Layer | None) -> int | None:
        if layer is None or self.architecture is None or layer not in self.architecture.layer_order:
            return None
        return self.architecture.layer_order.index(layer)

    def role(self, module_id: str) -> str | None:
        if self.architecture is None:
            return None
        return next((r.role for r in self.architecture.roles if r.module_id == module_id), None)

    def _forbidden(self) -> set[tuple[str, str]]:
        if self.architecture is None:
            return set()
        return {(r.source, r.target) for r in self.architecture.rules if not r.allowed}

    # --- edges -----------------------------------------------------------------------------------------------
    def _file_edges(self) -> dict[tuple[str, str], AggEdge]:
        forbidden = self._forbidden()
        result: dict[tuple[str, str], AggEdge] = {}
        for edge in self.graph.edges:
            if edge.kind not in STRUCTURAL and edge.kind not in CONTRACT:
                continue
            a, b = self.file_of(edge.source), self.file_of(edge.target)
            if not a or not b or a == b:
                continue
            agg = result.setdefault((a, b), AggEdge(a, b))
            agg.weight += edge.weight
            agg.product_weight += edge.product_weight
            agg.contract |= edge.kind in CONTRACT
            agg.ids.add(edge.id)
            la, lb = self.layer_of_file(a), self.layer_of_file(b)
            agg.violation |= la is not None and lb is not None and (la.value, lb.value) in forbidden
        return dict(sorted(result.items()))

    def add_contract_edges(self, contracts: ContractIndex | None) -> None:
        for edge in contracts.edges if contracts else ():
            a, b = self.file_of(edge.source), self.file_of(edge.target)
            if a and b and a != b:
                agg = self.file_edges.setdefault((a, b), AggEdge(a, b))
                agg.weight += edge.weight
                agg.contract = True
                agg.ids.add(edge.id)
        self.file_edges = dict(sorted(self.file_edges.items()))
        self.module_edges = self._module_edges()

    def aggregate(
        self, group: Callable[[str], str | None], keep: Callable[[str, str], bool]
    ) -> dict[tuple[str, str], AggEdge]:
        """File edges lifted to groups (dir/module); self-edges dropped."""
        result: dict[tuple[str, str], AggEdge] = {}
        for (a, b), e in self.file_edges.items():
            ga, gb = group(a), group(b)
            if not ga or not gb or ga == gb or not keep(ga, gb):
                continue
            agg = result.setdefault((ga, gb), AggEdge(ga, gb))
            agg.weight += e.weight
            agg.product_weight += e.product_weight
            agg.contract |= e.contract
            agg.violation |= e.violation
        return dict(sorted(result.items()))

    def _module_edges(self) -> dict[tuple[str, str], AggEdge]:
        assignment = self.partition.assignment
        result = self.aggregate(assignment.get, lambda _a, _b: True)
        # module-level edges of the graph keep their IDs (findings reference them, e.g. ARCH-001 edge_ids)
        for edge in self.graph.edges:
            source, target = self.entities.get(edge.source), self.entities.get(edge.target)
            if edge.kind is EdgeKind.CONTAINS or source is None or target is None:
                continue
            if (
                source.kind is EntityKind.MODULE
                and target.kind is EntityKind.MODULE
                and edge.source != edge.target
            ):
                agg = result.setdefault((edge.source, edge.target), AggEdge(edge.source, edge.target))
                if not agg.ids:
                    agg.weight, agg.product_weight = edge.weight, edge.product_weight
                agg.ids.add(edge.id)
                agg.contract |= edge.kind in CONTRACT
        return dict(sorted(result.items()))


def cycle_members(nodes: Iterable[str], edges: Iterable[AggEdge]) -> dict[str, int]:
    """Node → index of its cyclic SCC (only nodes that are part of a cycle)."""
    comps = cyclic_components(sorted(nodes), [(e.source, e.target, e.weight) for e in edges])
    return {n: i for i, comp in enumerate(comps) for n in comp}


def css_class(edge: AggEdge, cycles: dict[str, int]) -> str:
    if edge.source in cycles and cycles.get(edge.source) == cycles.get(edge.target):
        return "cycle"
    if edge.violation:
        return "violation"
    if edge.contract:
        return "contract"
    return "normal"
