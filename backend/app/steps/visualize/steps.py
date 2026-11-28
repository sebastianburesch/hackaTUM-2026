"""BE-20 steps: ``visualize.layout``, ``visualize.dsm``, ``visualize.treemap``, ``visualize.filegraph`` and
``visualize.images`` – server-side, deterministic, shared by UI and PowerPoint (Abschnitt 24)."""

from collections import defaultdict
from collections.abc import Callable
from typing import ClassVar

from pydantic import BaseModel, Field

from app.contracts.stages import Scope, Stage
from app.domain.ids import path_of
from app.domain.models.architecture import ArchitectureModel
from app.domain.models.common import BinaryArtifact, CoverageNote
from app.domain.models.contracts import ContractIndex
from app.domain.models.graph import CodeGraph, EntityKind, ModulePartition
from app.domain.models.history import CoChangeTable
from app.domain.models.parse import LocTable
from app.domain.models.testing import TestInventory
from app.domain.models.visual import (
    MAX_VISIBLE_NODES,
    CoChangePartner,
    CompactFileGraph,
    DsmCell,
    DsmView,
    GraphLevel,
    GraphNode,
    GraphView,
    GraphViewEdge,
    ImageRef,
    ImageSet,
    TreemapNode,
    TreemapView,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult, ToolUnavailableError
from app.ports.tools import ToolInvocation, ToolName
from app.steps.visualize._model import AggEdge, Projection, css_class, cycle_members
from app.steps.visualize.layout import Box, DotStyle, layout, to_dot

STRUCTURE_INPUTS = ("model.graph", "model.modules")


def projection(ctx: StepContext, optional: frozenset[str]) -> Projection:
    """Projection over the inputs; ``optional`` = the optional keys the calling step declared (reading an
    undeclared key raises ``UndeclaredInput``)."""
    loc = ctx.inputs.maybe("metrics.loc", LocTable) if "metrics.loc" in optional else None
    architecture = (
        ctx.inputs.maybe("model.architecture", ArchitectureModel)
        if "model.architecture" in optional
        else None
    )
    proj = Projection(
        graph=ctx.inputs.get("model.graph", CodeGraph),
        partition=ctx.inputs.get("model.modules", ModulePartition),
        architecture=architecture,
        loc={f"file:{e.path}": e.code for e in loc.files} if loc else {},
    )
    if "contracts.index" in optional:
        proj.add_contract_edges(ctx.inputs.maybe("contracts.index", ContractIndex))
    return proj


def _within(members: frozenset[str]) -> Callable[[str, str], bool]:
    return lambda a, b: a in members and b in members


class LayoutParams(StepParams):
    max_nodes: int = Field(default=MAX_VISIBLE_NODES, ge=2, le=MAX_VISIBLE_NODES)
    file_level: bool = True
    """Optional file level per directory."""
    dot_timeout_s: int = Field(default=120, ge=1)


def _aggregate(
    members: list[str], proj: Projection, scope_id: str, limit: int
) -> tuple[list[str], dict[str, str]]:
    """Keep the ``limit - 1`` largest members, merge the rest into one node (≤ 300 visible nodes per view)."""
    if len(members) <= limit:
        return members, {m: m for m in members}
    ordered = sorted(members, key=lambda m: (-proj.size(m), m))
    keep, rest = ordered[: limit - 1], ordered[limit - 1 :]
    rest_id = f"{scope_id}#rest"
    mapping = {m: m for m in keep} | dict.fromkeys(rest, rest_id)
    return [*sorted(keep), rest_id], mapping


def graph_view(
    ctx: StepContext,
    proj: Projection,
    level: GraphLevel,
    scope_id: str,
    members: list[str],
    edges: dict[tuple[str, str], AggEdge],
    breadcrumb: tuple[str, ...],
    params: LayoutParams,
) -> tuple[GraphView, str]:
    nodes, mapping = _aggregate(members, proj, scope_id, params.max_nodes)
    merged: dict[tuple[str, str], AggEdge] = {}
    for (a, b), e in edges.items():
        ma, mb = mapping.get(a), mapping.get(b)
        if ma is None or mb is None or ma == mb:
            continue
        agg = merged.setdefault((ma, mb), AggEdge(ma, mb))
        agg.weight += e.weight
        agg.product_weight += e.product_weight
        agg.contract |= e.contract
        agg.violation |= e.violation
        agg.ids |= e.ids
    rest_count = {n: sum(1 for v in mapping.values() if v == n) for n in nodes if n.endswith("#rest")}
    child_kind = {"module": EntityKind.DIR, "dir": EntityKind.FILE}.get(level)
    boxes = []
    for node in nodes:
        if node in rest_count:
            boxes.append(Box(node, f"+{rest_count[node]}"))
            continue
        layer = proj.layer_of_file(node) if level == "file" else proj.dominant_layer(node)
        boxes.append(Box(node, proj.label(node), proj.layer_rank(layer)))
    placed = layout(ctx, boxes, sorted(merged), params.dot_timeout_s)
    cycles = cycle_members(nodes, merged.values())
    view_nodes = []
    for box in boxes:
        p = placed.nodes[box.id]
        is_rest = box.id in rest_count
        layer = (
            None
            if is_rest
            else (proj.layer_of_file(box.id) if level == "file" else proj.dominant_layer(box.id))
        )
        view_nodes.append(
            GraphNode(
                id=box.id,
                label=box.label,
                x=p.x,
                y=p.y,
                width=p.width,
                height=p.height,
                size=sum(proj.size(m) for m, v in mapping.items() if v == box.id)
                if is_rest
                else proj.size(box.id),
                role=proj.role(box.id) if level == "module" else None,
                layer=layer,
                aggregated_count=rest_count.get(box.id, 1),
                has_children=bool(child_kind and not is_rest and proj.kids(box.id, child_kind)),
            )
        )
    kind = "imports"
    view_edges = tuple(
        GraphViewEdge(
            id=e.edge_id(kind),
            source=e.source,
            target=e.target,
            weight=round(e.weight, 6),
            product_weight=round(e.product_weight, 6),
            css_class=css_class(e, cycles),  # type: ignore[arg-type]
            points=placed.edges.get(key, ()),
        )
        for key, e in sorted(merged.items())
    )
    view = GraphView(
        level=level,
        scope_id=scope_id,
        nodes=tuple(view_nodes),
        edges=view_edges,
        width=placed.width,
        height=placed.height,
        breadcrumb=breadcrumb,
    )
    return view, placed.engine


@register_step
class LayoutStep(PipelineStep):
    id: ClassVar[str] = "visualize.layout"
    module_id: ClassVar[str] = "be-20"
    stage = Stage.VISUALIZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = STRUCTURE_INPUTS
    optional_requires: ClassVar[tuple[str, ...]] = ("model.architecture", "metrics.loc", "contracts.index")
    provides: ClassVar[tuple[str, ...]] = ("view.graph.*",)
    tools: ClassVar[tuple[ToolName, ...]] = (ToolName.DOT,)
    Params: ClassVar[type[StepParams]] = LayoutParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, LayoutParams)
        proj = projection(ctx, frozenset(self.optional_requires))
        views: dict[str, BaseModel] = {}
        engines: set[str] = set()

        def add(view: GraphView, engine: str) -> None:
            views[f"view.graph.{view.level}.{view.scope_id}"] = view
            engines.add(engine)

        for root in proj.roots():
            modules = proj.kids(root, EntityKind.MODULE)
            add(*graph_view(ctx, proj, "module", root, modules, proj.module_edges, (), params))
            for module in modules:
                dirs = proj.kids(module, EntityKind.DIR)
                if not dirs:
                    continue
                members = frozenset(dirs)
                dir_edges = proj.aggregate(proj.dir_of, _within(members))
                add(*graph_view(ctx, proj, "dir", module, dirs, dir_edges, (root,), params))
                if not params.file_level:
                    continue
                for directory in dirs:
                    files = proj.kids(directory, EntityKind.FILE)
                    if not files:
                        continue
                    inside = set(files)
                    file_edges = {
                        k: e for k, e in proj.file_edges.items() if k[0] in inside and k[1] in inside
                    }
                    add(*graph_view(ctx, proj, "file", directory, files, file_edges, (root, module), params))
        coverage = None
        if "builtin" in engines:
            coverage = CoverageNote(
                step_id=self.id,
                module_id=self.module_id,
                status="reduced",
                reason="dot not installed: built-in layered layout",
            )
        return StepResult(artifacts=dict(sorted(views.items())), coverage=coverage)


@register_step
class DsmStep(PipelineStep):
    """Module DSM sorted by layer, then name. Cell (i, j) = weight of the dependency of row i on column j;
    allowed dependencies lie above the diagonal, entries below are backward dependencies."""

    id: ClassVar[str] = "visualize.dsm"
    module_id: ClassVar[str] = "be-20"
    stage = Stage.VISUALIZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = STRUCTURE_INPUTS
    optional_requires: ClassVar[tuple[str, ...]] = ("model.architecture",)
    provides: ClassVar[tuple[str, ...]] = ("view.dsm.module",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        proj = projection(ctx, frozenset(self.optional_requires))
        modules = sorted(
            (m.id for m in proj.partition.modules),
            key=lambda m: (
                proj.layer_rank(proj.dominant_layer(m)) is None,
                proj.layer_rank(proj.dominant_layer(m)) or 0,
                proj.label(m),
                m,
            ),
        )
        index = {m: i for i, m in enumerate(modules)}
        edges = {k: e for k, e in proj.module_edges.items() if k[0] in index and k[1] in index}
        cycles = cycle_members(modules, edges.values())
        cells = []
        for (a, b), e in edges.items():
            row, col = index[a], index[b]
            in_cycle = a in cycles and cycles.get(a) == cycles.get(b)
            kind = "cycle" if in_cycle else ("forward" if col > row else "backward")
            cells.append(DsmCell(row=row, col=col, weight=round(e.weight, 6), kind=kind))  # type: ignore[arg-type]
        view = DsmView(
            entities=tuple(modules),
            labels=tuple(proj.label(m) for m in modules),
            cells=tuple(sorted(cells, key=lambda c: (c.row, c.col))),
        )
        return StepResult(artifacts={"view.dsm.module": view})


@register_step
class TreemapStep(PipelineStep):
    id: ClassVar[str] = "visualize.treemap"
    module_id: ClassVar[str] = "be-20"
    stage = Stage.VISUALIZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("model.modules",)
    optional_requires: ClassVar[tuple[str, ...]] = ("metrics.loc", "inventory.files")
    provides: ClassVar[tuple[str, ...]] = ("view.treemap",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        partition = ctx.inputs.get("model.modules", ModulePartition)
        loc = ctx.inputs.maybe("metrics.loc", LocTable)
        lines = {f"file:{e.path}": e.code for e in loc.files} if loc else {}
        by_module: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        for file_entity, module in sorted(partition.assignment.items()):
            path = path_of(file_entity) or file_entity
            directory = path.rsplit("/", 1)[0] if "/" in path else ""
            by_module[module][directory].append(file_entity)
        names = {m.id: m.name for m in partition.modules}
        module_nodes = []
        for module in sorted(by_module):
            dir_nodes = []
            for directory in sorted(by_module[module]):
                files = tuple(
                    TreemapNode(id=f, name=f.rsplit("/", 1)[-1], value=lines.get(f, 0))
                    for f in sorted(by_module[module][directory])
                )
                dir_nodes.append(
                    TreemapNode(
                        id=f"dir:{directory}",
                        name=directory.rsplit("/", 1)[-1] or "/",
                        value=sum(n.value for n in files),
                        children=files,
                    )
                )
            module_nodes.append(
                TreemapNode(
                    id=module,
                    name=names.get(module, module.split(":", 1)[-1]),
                    value=sum(n.value for n in dir_nodes),
                    children=tuple(dir_nodes),
                )
            )
        root = TreemapNode(
            id="repo:",
            name=ctx.analysis.repo_key or "repo",
            value=sum(n.value for n in module_nodes),
            children=tuple(module_nodes),
        )
        view = TreemapView(
            root=root, color_metrics=("hotspot_score", "revisions_12m", "defect_density", "loc_code")
        )
        return StepResult(artifacts={"view.treemap": view})


class FileGraphParams(StepParams):
    max_edges: int = Field(default=400_000, ge=1)
    """Above this, edges with weight < 1 inside a module are summarized away (size target < 3 MB gzip)."""
    cochange_partners: int = Field(default=5, ge=0)


@register_step
class FileGraphStep(PipelineStep):
    id: ClassVar[str] = "visualize.filegraph"
    module_id: ClassVar[str] = "be-20"
    stage = Stage.VISUALIZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = STRUCTURE_INPUTS
    optional_requires: ClassVar[tuple[str, ...]] = ("history.cochange", "tests.inventory", "contracts.index")
    provides: ClassVar[tuple[str, ...]] = ("view.filegraph",)
    Params: ClassVar[type[StepParams]] = FileGraphParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, FileGraphParams)
        proj = projection(ctx, frozenset(self.optional_requires))
        files = sorted(e.id for e in proj.graph.entities if e.kind is EntityKind.FILE)
        index = {f: i for i, f in enumerate(files)}
        modules = sorted({m.id for m in proj.partition.modules})
        module_index = {m: i for i, m in enumerate(modules)}
        module_of = tuple(module_index.get(proj.partition.assignment.get(f, ""), -1) for f in files)
        edges = [(index[a], index[b], round(e.weight, 6)) for (a, b), e in proj.file_edges.items()]
        summarized = False
        if len(edges) > params.max_edges:
            edges = [(s, t, w) for s, t, w in edges if w >= 1 or module_of[s] != module_of[t]]
            summarized = True
        product = [
            (index[a], index[b], round(e.product_weight, 6))
            for (a, b), e in proj.file_edges.items()
            if e.product_weight > 0
        ]
        cochange = ctx.inputs.maybe("history.cochange", CoChangeTable)
        partners: dict[int, list[CoChangePartner]] = defaultdict(list)
        for pair in cochange.pairs if cochange else ():
            if pair.a in index and pair.b in index:
                partners[index[pair.a]].append(
                    CoChangePartner(index=index[pair.b], probability=pair.confidence_ab)
                )
                partners[index[pair.b]].append(
                    CoChangePartner(index=index[pair.a], probability=pair.confidence_ba)
                )
        top_partners = {
            i: tuple(sorted(ps, key=lambda p: (-p.probability, p.index))[: params.cochange_partners])
            for i, ps in sorted(partners.items())
        }
        inventory = ctx.inputs.maybe("tests.inventory", TestInventory)
        test_paths = {f"file:{t.path}" for t in inventory.files} if inventory else set()
        tests = tuple(
            index[f] for f in files if f in test_paths or bool(proj.entities[f].attributes.get("test", False))
        )
        endpoints: dict[int, list[str]] = defaultdict(list)
        for entity in proj.graph.entities:
            if entity.kind is EntityKind.ENDPOINT and entity.parent_id in index:
                endpoints[index[entity.parent_id]].append(entity.id)
        view = CompactFileGraph(
            paths=tuple(path_of(f) or f for f in files),
            modules=tuple(modules),
            module_of=module_of,
            edges=tuple(edges),
            product_edges=tuple(product),
            cochange=top_partners,
            tests=tests,
            endpoints={i: tuple(sorted(e)) for i, e in sorted(endpoints.items())},
            summarized=summarized,
        )
        return StepResult(artifacts={"view.filegraph": view})


class ImageParams(StepParams):
    dpi: int = Field(default=144, ge=72)
    """2× resolution for PowerPoint and report."""
    top_cycles: int = Field(default=3, ge=0)
    node_color: str = "#E8EEF7"
    border_color: str = "#3B5B8C"
    edge_color: str = "#7A869A"
    highlight_color: str = "#C0392B"
    """[OFFEN] palette – to be replaced by the values of ``pptx-theme.json`` (design tokens)."""
    timeout_s: int = Field(default=120, ge=1)


def png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("dot did not return a PNG")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


@register_step
class ImagesStep(PipelineStep):
    id: ClassVar[str] = "visualize.images"
    module_id: ClassVar[str] = "be-20"
    stage = Stage.VISUALIZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = STRUCTURE_INPUTS
    optional_requires: ClassVar[tuple[str, ...]] = ("model.architecture",)
    provides: ClassVar[tuple[str, ...]] = ("view.images", "view.images.*")
    optional: ClassVar[bool] = True
    tools: ClassVar[tuple[ToolName, ...]] = (ToolName.DOT,)
    Params: ClassVar[type[StepParams]] = ImageParams

    def _render(
        self,
        ctx: StepContext,
        params: ImageParams,
        boxes: list[Box],
        edges: list[tuple[str, str]],
        highlighted: set[tuple[str, str]],
    ) -> bytes:
        style = DotStyle(
            node=params.node_color,
            border=params.border_color,
            edge=params.edge_color,
            highlight=params.highlight_color,
            highlighted=frozenset(highlighted),
        )
        out = ctx.tools.run(
            ToolInvocation(
                tool=ToolName.DOT,
                args=("-Tpng", f"-Gdpi={params.dpi}"),
                cwd=ctx.scratch,
                timeout_s=params.timeout_s,
                stdin_bytes=to_dot(boxes, edges, style).encode("utf-8"),
            )
        )
        if out.exit_code != 0:
            raise RuntimeError(f"dot failed ({out.exit_code}): {out.stderr[-2000:].decode(errors='replace')}")
        return out.stdout

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ImageParams)
        if ctx.tools.version(ToolName.DOT) is None:
            raise ToolUnavailableError(ToolName.DOT)
        proj = projection(ctx, frozenset(self.optional_requires))
        modules = sorted(m.id for m in proj.partition.modules)
        edges = {k: e for k, e in proj.module_edges.items() if k[0] in modules and k[1] in modules}
        cycles = cycle_members(modules, edges.values())
        cycle_edges = {k for k in edges if k[0] in cycles and cycles.get(k[0]) == cycles.get(k[1])}
        boxes = [Box(m, proj.label(m), proj.layer_rank(proj.dominant_layer(m))) for m in modules]
        images: list[tuple[str, str, bytes]] = [
            ("module_graph", "Modulgraph", self._render(ctx, params, boxes, sorted(edges), cycle_edges))
        ]
        groups: dict[int, list[str]] = defaultdict(list)
        for module, group in cycles.items():
            groups[group].append(module)
        ranked = sorted((sorted(g) for g in groups.values()), key=lambda g: (-len(g), g))
        for i, members in enumerate(ranked[: params.top_cycles], start=1):
            inside = set(members)
            sub_edges = sorted(k for k in edges if k[0] in inside and k[1] in inside)
            sub_boxes = [b for b in boxes if b.id in inside]
            alt = "Zyklus: " + ", ".join(proj.label(m) for m in members)
            images.append(
                (f"cycle_{i}", alt, self._render(ctx, params, sub_boxes, sub_edges, set(sub_edges)))
            )
        artifacts: dict[str, BaseModel] = {}
        refs = []
        for image_id, alt, data in images:
            width, height = png_size(data)
            key = f"view.images.{image_id}"
            artifacts[key] = BinaryArtifact(media_type="image/png", data=data)
            refs.append(ImageRef(id=image_id, artifact_key=key, width=width, height=height, alt=alt))
        artifacts["view.images"] = ImageSet(images=tuple(refs))
        return StepResult(artifacts=artifacts)
