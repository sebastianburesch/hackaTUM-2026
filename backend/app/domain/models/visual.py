"""Server-side pre-computed visualizations (Abschnitt 14.2, BE-20)."""

from typing import Literal, Self

from pydantic import Field, model_validator

from app.domain.models.common import Layer, Model, NonEmptyStr

MAX_VISIBLE_NODES = 300

GraphLevel = Literal["subsystem", "module", "dir", "file"]


class GraphNode(Model):
    id: NonEmptyStr
    """Entity ID; metrics and findings attach via this ID as overlay."""
    label: NonEmptyStr
    x: float
    y: float
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    size: int = Field(ge=0)
    """Code LOC."""
    role: str | None = None
    layer: Layer | None = None
    aggregated_count: int = Field(default=1, ge=1)
    """> 1 when several entities were aggregated to stay below 300 visible nodes."""
    has_children: bool = False


class GraphViewEdge(Model):
    id: NonEmptyStr
    """Edge ID from ``model.graph`` (or ``contracts.index``)."""
    source: NonEmptyStr
    target: NonEmptyStr
    weight: float = Field(ge=0)
    product_weight: float = Field(default=0.0, ge=0)
    css_class: Literal["normal", "cycle", "violation", "contract"]
    points: tuple[tuple[float, float], ...] = ()
    """Spline control points from Graphviz (optional)."""


class GraphView(Model):
    """Artifact ``view.graph.<level>.<scope_id>``."""

    level: GraphLevel
    scope_id: NonEmptyStr
    """Entity ID of the scope (``repo:`` for the top level)."""
    nodes: tuple[GraphNode, ...] = Field(max_length=MAX_VISIBLE_NODES)
    edges: tuple[GraphViewEdge, ...]
    width: float = Field(ge=0)
    height: float = Field(ge=0)
    breadcrumb: tuple[str, ...] = ()
    """Entity IDs from the root to the scope."""

    @model_validator(mode="after")
    def _edges_reference_nodes(self) -> Self:
        known = {n.id for n in self.nodes}
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError(f"view edge {edge.id} references a node outside the view")
        return self


def graph_view_key(level: GraphLevel, scope_id: str) -> str:
    """``view.graph.<level>.<scope_id>``; the scope ID is used verbatim (it is URL-encoded by the API)."""
    return f"view.graph.{level}.{scope_id}"


class DsmCell(Model):
    row: int = Field(ge=0)
    col: int = Field(ge=0)
    weight: float = Field(ge=0)
    kind: Literal["forward", "backward", "cycle"]


class DsmView(Model):
    """Artifact ``view.dsm.module``. Cell (i, j) = weight of the dependency of row i on column j; allowed
    dependencies lie ABOVE the diagonal, entries BELOW are backward dependencies (BE-20 convention)."""

    entities: tuple[str, ...]
    labels: tuple[str, ...]
    cells: tuple[DsmCell, ...]
    ordering: Literal["layer_then_name"] = "layer_then_name"

    @model_validator(mode="after")
    def _shape(self) -> Self:
        n = len(self.entities)
        if len(self.labels) != n:
            raise ValueError("labels and entities must have the same length")
        for cell in self.cells:
            if cell.row >= n or cell.col >= n:
                raise ValueError("DSM cell outside matrix")
        return self


class TreemapNode(Model):
    id: NonEmptyStr
    name: NonEmptyStr
    value: int = Field(ge=0)
    """Code LOC."""
    children: tuple["TreemapNode", ...] = ()


class TreemapView(Model):
    """Artifact ``view.treemap``: hierarchy module → directory → file."""

    root: TreemapNode
    color_metrics: tuple[str, ...] = ()
    """Metric IDs available as colour overlay (values via ``/metrics/{metric_id}``)."""


class CoChangePartner(Model):
    index: int = Field(ge=0)
    probability: float = Field(ge=0.0, le=1.0)


class CompactFileGraph(Model):
    """Artifact ``view.filegraph``: indexed file graph for client-side impact analysis (FE-14) and the
    simulator (FE-09). Target size < 3 MB gzip for Artemis."""

    paths: tuple[str, ...]
    modules: tuple[str, ...]
    module_of: tuple[int, ...]
    """Index into ``modules`` per path."""
    edges: tuple[tuple[int, int, float], ...]
    """``[source, target, weight]`` (product weight in ``product_edges``)."""
    product_edges: tuple[tuple[int, int, float], ...] = ()
    cochange: dict[int, tuple[CoChangePartner, ...]] = Field(default_factory=dict)
    tests: tuple[int, ...] = ()
    """Indices of test files."""
    endpoints: dict[int, tuple[str, ...]] = Field(default_factory=dict)
    """Path index → endpoint IDs declared in that file."""
    summarized: bool = False
    """``True`` when weak intra-module edges were merged to meet the size budget (documented)."""

    @model_validator(mode="after")
    def _indices(self) -> Self:
        n = len(self.paths)
        if len(self.module_of) != n:
            raise ValueError("module_of must have one entry per path")
        if any(not 0 <= m < len(self.modules) for m in self.module_of):
            raise ValueError("module index out of range")
        for s, t, _ in (*self.edges, *self.product_edges):
            if not (0 <= s < n and 0 <= t < n):
                raise ValueError("edge index out of range")
        return self


class ImageRef(Model):
    id: NonEmptyStr
    """E.g. ``module_graph``, ``cycle_1``."""
    artifact_key: NonEmptyStr
    """Key of the binary artifact holding the PNG (``view.images.<id>``)."""
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    alt: str


class ImageSet(Model):
    """Artifact ``view.images`` (Graphviz PNG 2× for PowerPoint and report)."""

    images: tuple[ImageRef, ...]
