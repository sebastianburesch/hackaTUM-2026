"""Deterministic layouts (BE-20): Graphviz ``dot -Tjson`` (``rankdir=TB``, layers as ``rank=same``, sorted input,
fixed attributes) and a built-in layered fallback with the same contract when ``dot`` is not installed.

Coordinates are in points, origin top-left; a node position is its top-left corner."""

import json
from collections import defaultdict
from dataclasses import dataclass

from app.domain.algorithms.graph import condensation
from app.pipeline.context import StepContext
from app.ports.tools import ToolInvocation, ToolName

POINTS_PER_INCH = 72.0
NODE_HEIGHT = 40.0
H_GAP = 40.0
V_GAP = 80.0


@dataclass(frozen=True)
class Box:
    id: str
    label: str
    rank: int | None = None
    """Layer rank (``rank=same`` group); ``None`` = let the layout decide."""

    @property
    def width(self) -> float:
        return float(max(80, min(240, 7 * len(self.label) + 24)))


@dataclass(frozen=True)
class Placed:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Layout:
    nodes: dict[str, Placed]
    edges: dict[tuple[str, str], tuple[tuple[float, float], ...]]
    width: float
    height: float
    engine: str


def _r(value: float) -> float:
    return round(value, 2)


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


@dataclass(frozen=True)
class DotStyle:
    """Colours for rendered images (PNG). [OFFEN] palette: replace with the values of ``pptx-theme.json``."""

    node: str
    border: str
    edge: str
    highlight: str
    highlighted: frozenset[tuple[str, str]] = frozenset()


def to_dot(boxes: list[Box], edges: list[tuple[str, str]], style: DotStyle | None = None) -> str:
    lines = [
        "digraph G {",
        '  graph [rankdir=TB, nodesep=0.5, ranksep=0.9, splines=true, ordering=out, fontname="Helvetica"];',
        '  node [shape=box, fixedsize=true, fontname="Helvetica", fontsize=11];',
    ]
    if style is not None:
        lines.append(f'  node [style="rounded,filled", fillcolor="{style.node}", color="{style.border}"];')
        lines.append(f'  edge [color="{style.edge}"];')
    for box in sorted(boxes, key=lambda b: b.id):
        lines.append(
            f"  {_quote(box.id)} [label={_quote(box.label)}, width={box.width / POINTS_PER_INCH:.4f}, "
            f"height={NODE_HEIGHT / POINTS_PER_INCH:.4f}];"
        )
    ranks: dict[int, list[str]] = defaultdict(list)
    for box in boxes:
        if box.rank is not None:
            ranks[box.rank].append(box.id)
    for rank in sorted(ranks):
        members = "; ".join(_quote(n) for n in sorted(ranks[rank]))
        lines.append(f"  {{ rank=same; {members}; }}")
    for source, target in sorted(edges):
        extra = ""
        if style is not None and (source, target) in style.highlighted:
            extra = f' [color="{style.highlight}", penwidth=2]'
        lines.append(f"  {_quote(source)} -> {_quote(target)}{extra};")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _points(pos: str, height: float) -> tuple[tuple[float, float], ...]:
    result = []
    for token in pos.split():
        if token.startswith(("e,", "s,")):
            token = token[2:]
        x, _, y = token.partition(",")
        result.append((_r(float(x)), _r(height - float(y))))
    return tuple(result)


def dot_layout(ctx: StepContext, boxes: list[Box], edges: list[tuple[str, str]], timeout_s: int) -> Layout:
    out = ctx.tools.run(
        ToolInvocation(
            tool=ToolName.DOT,
            args=("-Tjson",),
            cwd=ctx.scratch,
            timeout_s=timeout_s,
            stdin_bytes=to_dot(boxes, edges).encode("utf-8"),
        )
    )
    if out.exit_code != 0:
        raise RuntimeError(f"dot failed ({out.exit_code}): {out.stderr[-2000:].decode(errors='replace')}")
    data = json.loads(out.stdout)
    _x0, _y0, width, height = (float(v) for v in data["bb"].split(","))
    names: dict[int, str] = {}
    nodes: dict[str, Placed] = {}
    for obj in data.get("objects", []):
        if "pos" not in obj or "name" not in obj:
            continue
        names[obj["_gvid"]] = obj["name"]
        cx, cy = (float(v) for v in obj["pos"].split(","))
        w, h = float(obj["width"]) * POINTS_PER_INCH, float(obj["height"]) * POINTS_PER_INCH
        nodes[obj["name"]] = Placed(_r(cx - w / 2), _r(height - cy - h / 2), _r(w), _r(h))
    routed: dict[tuple[str, str], tuple[tuple[float, float], ...]] = {}
    for edge in data.get("edges", []):
        key = (names[edge["tail"]], names[edge["head"]])
        routed[key] = _points(edge.get("pos", ""), height)
    return Layout(nodes, routed, _r(width), _r(height), "dot")


def builtin_layout(boxes: list[Box], edges: list[tuple[str, str]]) -> Layout:
    """Layered layout: ranks from the architecture layers where known, else longest path on the condensation
    (cycles share a rank); order inside a rank by the barycenter of the predecessors, ties by ID."""
    ids = sorted(b.id for b in boxes)
    by_id = {b.id: b for b in boxes}
    comp_of, comps, dag = condensation(ids, [(s, t, 1.0) for s, t in edges])
    comp_rank: dict[int, int] = {}
    preds: dict[int, set[int]] = defaultdict(set)
    for a, b in dag:
        preds[b].add(a)
    for index in sorted(range(len(comps)), key=lambda i: comps[i]):
        comp_rank.setdefault(index, 0)
    changed = True
    while changed:  # longest path on the DAG (small graphs, ≤ 300 nodes)
        changed = False
        for b, sources in preds.items():
            longest = 1 + max(comp_rank[a] for a in sources)
            if longest > comp_rank[b]:
                comp_rank[b] = longest
                changed = True
    known = [b.rank for b in boxes if b.rank is not None]
    offset = (max(known) + 1) if known else 0

    def rank_of(n: str) -> int:
        known_rank = by_id[n].rank
        return known_rank if known_rank is not None else offset + comp_rank[comp_of[n]]

    rank = {n: rank_of(n) for n in ids}
    rows: dict[int, list[str]] = defaultdict(list)
    for n in ids:
        rows[rank[n]].append(n)
    incoming: dict[str, list[str]] = defaultdict(list)
    for s, t in edges:
        incoming[t].append(s)
    order: dict[str, float] = {}
    for r in sorted(rows):

        def bary(n: str) -> tuple[float, str]:
            placed = [order[p] for p in incoming[n] if p in order]
            return (sum(placed) / len(placed) if placed else float("inf"), n)

        rows[r].sort(key=bary)
        for i, n in enumerate(rows[r]):
            order[n] = float(i)
    row_widths = {r: sum(by_id[n].width for n in row) + H_GAP * (len(row) - 1) for r, row in rows.items()}
    total_width = max(row_widths.values(), default=0.0)
    nodes: dict[str, Placed] = {}
    for level, r in enumerate(sorted(rows)):
        x = (total_width - row_widths[r]) / 2
        y = level * (NODE_HEIGHT + V_GAP)
        for n in rows[r]:
            nodes[n] = Placed(_r(x), _r(y), by_id[n].width, NODE_HEIGHT)
            x += by_id[n].width + H_GAP
    routed: dict[tuple[str, str], tuple[tuple[float, float], ...]] = {
        (s, t): (
            (_r(nodes[s].x + nodes[s].width / 2), _r(nodes[s].y + NODE_HEIGHT)),
            (_r(nodes[t].x + nodes[t].width / 2), _r(nodes[t].y)),
        )
        for s, t in sorted(edges)
        if s in nodes and t in nodes
    }
    height = len(rows) * NODE_HEIGHT + max(0, len(rows) - 1) * V_GAP
    return Layout(nodes, routed, _r(total_width), _r(height), "builtin")


def layout(ctx: StepContext, boxes: list[Box], edges: list[tuple[str, str]], timeout_s: int) -> Layout:
    if not boxes:
        return Layout({}, {}, 0.0, 0.0, "none")
    if ctx.tools.version(ToolName.DOT) is not None:
        return dot_layout(ctx, boxes, edges, timeout_s)
    return builtin_layout(boxes, edges)
