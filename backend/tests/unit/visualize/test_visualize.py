"""BE-20 · acceptance (Abschnitt 24): identical layout for two runs, ≤ 300 nodes per view, the module cycle is
marked on the edges the findings reference; one check per further step; one adapter test per dot output format."""

import json
import struct
import zlib
from pathlib import Path

import pytest

from app.domain.canonical import canonical_json
from app.domain.ids import edge_id, module_id
from app.domain.models.common import BinaryArtifact
from app.domain.models.graph import CodeGraph, Edge, EdgeKind, Entity, EntityKind, ModuleInfo, ModulePartition
from app.domain.models.visual import CompactFileGraph, DsmView, GraphView, ImageSet, TreemapView
from app.pipeline.step import NoParams, ToolUnavailableError
from app.ports.tools import ToolInvocation, ToolName, ToolOutput
from app.steps.visualize.layout import Box, dot_layout
from app.steps.visualize.steps import (
    DsmStep,
    FileGraphParams,
    FileGraphStep,
    ImageParams,
    ImagesStep,
    LayoutParams,
    LayoutStep,
    TreemapStep,
)
from tests.support import make_context

CYCLE_EDGES = {"1ebb78ef8e9f", "48855e803a11"}  # module:order ↔ module:payment, referenced by ARCH-001


def _png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IEND", b"")


class FakeDot:
    """ToolRunner with ``dot`` installed: ``-Tpng`` returns a tiny PNG, ``-Tjson`` a fixed layout."""

    def __init__(self, json_output: bytes = b"") -> None:
        self.json_output = json_output
        self.calls: list[ToolInvocation] = []

    def version(self, tool: ToolName) -> str | None:
        return "2.42.2-7+deb12u1" if tool is ToolName.DOT else None

    def run(self, inv: ToolInvocation) -> ToolOutput:
        self.calls.append(inv)
        out = _png(640, 320) if "-Tpng" in inv.args else self.json_output
        return ToolOutput(exit_code=0, stdout=out, stderr=b"", duration_ms=1, tool_version="2.42.2-7+deb12u1")


def test_layout_is_deterministic_and_marks_the_cycle(tmp_path: Path) -> None:
    step = LayoutStep()
    first = step.run(make_context(step, "layered-java", tmp=tmp_path / "a"), LayoutParams())
    second = step.run(make_context(step, "layered-java", tmp=tmp_path / "b"), LayoutParams())
    assert [canonical_json(v) for v in first.artifacts.values()] == [
        canonical_json(v) for v in second.artifacts.values()
    ]
    root = first.artifacts["view.graph.module.repo:"]
    assert isinstance(root, GraphView)
    assert {e.id for e in root.edges if e.css_class == "cycle"} == CYCLE_EDGES
    assert all(isinstance(v, GraphView) and len(v.nodes) <= 300 for v in first.artifacts.values())
    assert any(k.startswith("view.graph.dir.module:") for k in first.artifacts)
    assert first.coverage is not None and "built-in" in first.coverage.reason


def test_layout_aggregates_above_300_nodes(tmp_path: Path) -> None:
    names = [f"m{i:03d}" for i in range(350)]
    entities = [Entity(id="repo:", kind=EntityKind.REPO, name="repo")] + [
        Entity(id=module_id(n), kind=EntityKind.MODULE, name=n, attributes={"code_lines": i})
        for i, n in enumerate(names)
    ]
    contains = [
        Edge(
            id=edge_id("contains", "repo:", module_id(n)),
            source="repo:",
            target=module_id(n),
            kind=EdgeKind.CONTAINS,
            weight=1,
        )
        for n in names
    ]
    graph = CodeGraph(
        entities=tuple(sorted(entities, key=lambda e: e.id)),
        edges=tuple(sorted(contains, key=lambda e: e.id)),
    )
    partition = ModulePartition(
        modules=tuple(ModuleInfo(id=module_id(n), name=n, file_count=0, code_lines=0) for n in names),
        assignment={},
        partition_reason="test",
    )
    step = LayoutStep()
    ctx = make_context(
        step, "layered-java", tmp=tmp_path, extra_inputs={"model.graph": graph, "model.modules": partition}
    )
    view = step.run(ctx, LayoutParams()).artifacts["view.graph.module.repo:"]
    assert isinstance(view, GraphView)
    assert len(view.nodes) == 300 and view.nodes[-1].aggregated_count == 51


def test_dot_json_adapter(tmp_path: Path) -> None:
    # dot 2.42 ``-Tjson`` shape: bb in points, node pos = centre, width/height in inches, y axis upwards
    output = json.dumps(
        {
            "bb": "0,0,170,140",
            "objects": [
                {"_gvid": 0, "name": "module:a", "pos": "85,120", "width": "1.1111", "height": "0.55556"},
                {"_gvid": 1, "name": "module:b", "pos": "85,20", "width": "1.1111", "height": "0.55556"},
            ],
            "edges": [
                {"_gvid": 0, "tail": 0, "head": 1, "pos": "e,85,36.1 85,103.7 85,91.6 85,75.5 85,61.6"}
            ],
        }
    ).encode()
    tools = FakeDot(output)
    step = LayoutStep()
    ctx = make_context(step, "layered-java", tools=tools, tmp=tmp_path)
    result = dot_layout(ctx, [Box("module:a", "a"), Box("module:b", "b")], [("module:a", "module:b")], 10)
    assert result.engine == "dot" and tools.calls[0].args == ("-Tjson",)
    assert b"rankdir=TB" in (tools.calls[0].stdin_bytes or b"")
    a, b = result.nodes["module:a"], result.nodes["module:b"]
    assert (a.x, a.y, a.width, a.height) == (45.0, 0.0, 80.0, 40.0)
    assert b.y > a.y  # flipped to a top-left origin
    assert result.edges[("module:a", "module:b")][0] == (85.0, 103.9)


def test_dsm_puts_the_cycle_on_both_sides_of_the_diagonal(tmp_path: Path) -> None:
    step = DsmStep()
    view = step.run(make_context(step, "layered-java", tmp=tmp_path), NoParams()).artifacts["view.dsm.module"]
    assert isinstance(view, DsmView)
    order, payment = view.entities.index("module:order"), view.entities.index("module:payment")
    kinds = {(c.row, c.col): c.kind for c in view.cells}
    assert kinds[(order, payment)] == kinds[(payment, order)] == "cycle"


def test_treemap_sums_code_lines(tmp_path: Path) -> None:
    step = TreemapStep()
    view = step.run(make_context(step, "layered-java", tmp=tmp_path), NoParams()).artifacts["view.treemap"]
    assert isinstance(view, TreemapView)
    assert view.root.value == sum(m.value for m in view.root.children) > 0
    assert {m.id for m in view.root.children} >= {"module:order", "module:payment"}


def test_filegraph_indexes_are_consistent(tmp_path: Path) -> None:
    step = FileGraphStep()
    view = step.run(make_context(step, "layered-java", tmp=tmp_path), FileGraphParams()).artifacts[
        "view.filegraph"
    ]
    assert isinstance(view, CompactFileGraph)
    n = len(view.paths)
    assert len(view.module_of) == n and view.edges
    assert all(0 <= s < n and 0 <= t < n for s, t, _ in view.edges)


def test_images_need_dot_and_render_module_graph_and_cycles(tmp_path: Path) -> None:
    step = ImagesStep()
    with pytest.raises(ToolUnavailableError):
        step.run(make_context(step, "layered-java", tmp=tmp_path / "none"), ImageParams())
    result = step.run(
        make_context(step, "layered-java", tools=FakeDot(), tmp=tmp_path / "dot"), ImageParams()
    )
    images = result.artifacts["view.images"]
    assert isinstance(images, ImageSet)
    assert [i.id for i in images.images] == ["module_graph", "cycle_1"]
    assert (images.images[0].width, images.images[0].height) == (640, 320)
    png = result.artifacts["view.images.module_graph"]
    assert isinstance(png, BinaryArtifact) and png.media_type == "image/png"
