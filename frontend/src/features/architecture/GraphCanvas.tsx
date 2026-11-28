/**
 * Architecture graph (FE-03) on the preset positions of `visualize.layout` (Graphviz, Abschnitt BE-20): node size =
 * LOC, edge width = weight, red = cycle/violation, dashed = hidden coupling (D1). Hover highlights neighbours,
 * click opens the entity drawer, double click drills down. At most 300 nodes are drawn (Abschnitt 28.14).
 */
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { cn } from "../../lib/cn";
import type { Graph, GraphNode } from "./api";

export interface Overlay {
  /** Value per node id for the colour overlay (null = no data). */
  values: Map<string, number>;
  max: number;
}

export interface HiddenEdge {
  source: string;
  target: string;
  probability: number;
}

const OVERLAY_STEPS = ["opacity-30", "opacity-50", "opacity-70", "opacity-90", "opacity-100"];

export function GraphCanvas({
  graph,
  problemsOnly,
  hidden,
  overlay,
  focus,
  selected,
  onSelect,
  onDrill,
}: {
  graph: Graph;
  problemsOnly: boolean;
  hidden: HiddenEdge[];
  overlay: Overlay | null;
  focus: Set<string>;
  selected: string | null;
  onSelect: (node: GraphNode) => void;
  onDrill: (node: GraphNode) => void;
}) {
  const { t } = useTranslation("architecture");
  const [hover, setHover] = useState<string | null>(null);

  const { nodes, edges } = useMemo(() => {
    const problemIds = new Set(graph.edges.filter((e) => e.cssClass !== "normal").flatMap((e) => [e.source, e.target]));
    const keep = problemsOnly ? graph.nodes.filter((n) => problemIds.has(n.id) || focus.has(n.id)) : graph.nodes;
    const visible = keep.slice(0, 300);
    const ids = new Set(visible.map((n) => n.id));
    return { nodes: visible, edges: graph.edges.filter((e) => ids.has(e.source) && ids.has(e.target) && (!problemsOnly || e.cssClass !== "normal" || focus.has(e.id))) };
  }, [graph, problemsOnly, focus]);

  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const neighbours = useMemo(() => {
    if (!hover) return null;
    const set = new Set([hover]);
    for (const e of edges) {
      if (e.source === hover) set.add(e.target);
      if (e.target === hover) set.add(e.source);
    }
    return set;
  }, [hover, edges]);

  if (!nodes.length) return <p className="py-8 text-center text-small text-fg-secondary">{t("graph.empty")}</p>;

  const pad = 24;
  const minX = Math.min(...nodes.map((n) => n.x)) - pad;
  const minY = Math.min(...nodes.map((n) => n.y)) - pad;
  const maxX = Math.max(...nodes.map((n) => n.x + n.width)) + pad;
  const maxY = Math.max(...nodes.map((n) => n.y + n.height)) + pad;
  const maxWeight = Math.max(1, ...edges.map((e) => e.weight));
  const centre = (n: GraphNode) => ({ x: n.x + n.width / 2, y: n.y + n.height / 2 });
  const dim = (id: string) => (neighbours && !neighbours.has(id)) || (focus.size > 0 && !focus.has(id) && !neighbours);
  const problems = edges.filter((e) => e.cssClass !== "normal");
  const summary = t("graph.summary", {
    nodes: nodes.length,
    edges: edges.length,
    problems: problems.map((e) => `${byId.get(e.source)?.label ?? e.source} → ${byId.get(e.target)?.label ?? e.target} (${t(`edge.${e.cssClass}`)})`).join(", ") || "–",
  });

  return (
    <div className="overflow-auto rounded-md border border-border bg-surface-subtle">
      <svg viewBox={`${minX} ${minY} ${maxX - minX} ${maxY - minY}`} role="img" aria-label={summary} className="h-auto min-h-72 w-full" style={{ maxHeight: 640 }}>
        <defs>
          {(["normal", "cycle", "violation", "contract"] as const).map((kind) => (
            <marker key={kind} id={`arrow-${kind}`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M0,0 L8,4 L0,8 z" className={edgeFill(kind)} />
            </marker>
          ))}
        </defs>
        {hidden.map((h) => {
          const a = byId.get(h.source);
          const b = byId.get(h.target);
          if (!a || !b) return null;
          const pa = centre(a);
          const pb = centre(b);
          return (
            <line key={`${h.source}|${h.target}`} x1={pa.x} y1={pa.y} x2={pb.x} y2={pb.y} strokeDasharray="6 4" strokeWidth={1.5} className="stroke-warning-text">
              <title>{t("graph.hiddenTitle", { a: a.label, b: b.label, p: Math.round(h.probability * 100) })}</title>
            </line>
          );
        })}
        {edges.map((e) => {
          const a = byId.get(e.source);
          const b = byId.get(e.target);
          if (!a || !b) return null;
          const pts = (e.points as [number, number][] | undefined) ?? [];
          const d = pts.length >= 2 ? `M${pts.map(([x, y]) => `${x},${y}`).join(" L")}` : `M${centre(a).x},${centre(a).y} L${centre(b).x},${centre(b).y}`;
          const faded = (neighbours && !(neighbours.has(e.source) && neighbours.has(e.target))) || (focus.size > 0 && !focus.has(e.id) && !(focus.has(e.source) && focus.has(e.target)) && !neighbours);
          return (
            <path
              key={e.id}
              d={d}
              fill="none"
              markerEnd={`url(#arrow-${e.cssClass})`}
              strokeWidth={1 + 3 * (e.weight / maxWeight)}
              strokeDasharray={e.cssClass === "contract" ? "2 3" : undefined}
              className={cn(edgeStroke(e.cssClass), faded && "opacity-15")}
            >
              <title>{`${a.label} → ${b.label} · ${t(`edge.${e.cssClass}`)} · ${t("graph.weight", { w: e.weight })}`}</title>
            </path>
          );
        })}
        {nodes.map((n) => {
          const value = overlay?.values.get(n.id);
          const step = overlay && value !== undefined ? OVERLAY_STEPS[Math.min(4, Math.floor((value / (overlay.max || 1)) * 4.999))] : undefined;
          return (
            <g
              key={n.id}
              role="button"
              tabIndex={0}
              aria-label={`${n.label}${n.hasChildren ? `, ${t("graph.drillHint")}` : ""}`}
              onMouseEnter={() => setHover(n.id)}
              onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(n.id)}
              onBlur={() => setHover(null)}
              onClick={() => onSelect(n)}
              onDoubleClick={() => n.hasChildren && onDrill(n)}
              onKeyDown={(ev) => {
                if (ev.key === "Enter") onSelect(n);
                if (ev.key === "ArrowDown" && n.hasChildren) onDrill(n);
              }}
              className={cn("cursor-pointer outline-none", dim(n.id) && "opacity-25")}
            >
              <title>{`${n.label} (${n.id})${n.layer ? ` · ${t(`layer.${n.layer}`, { defaultValue: n.layer })}` : ""} · ${t("graph.size", { size: n.size })}`}</title>
              <rect
                x={n.x}
                y={n.y}
                width={n.width}
                height={n.height}
                rx={6}
                strokeWidth={selected === n.id || focus.has(n.id) ? 3 : 1}
                className={cn(
                  overlay ? "fill-accent-400" : "fill-surface",
                  step,
                  selected === n.id || focus.has(n.id) ? "stroke-accent-500" : "stroke-graph-node",
                )}
              />
              <text x={n.x + n.width / 2} y={n.y + n.height / 2 + 4} textAnchor="middle" className="pointer-events-none fill-fg text-[12px] font-semibold">
                {n.label.length > 18 ? `${n.label.slice(0, 17)}…` : n.label}
              </text>
              {n.hasChildren ? (
                <text x={n.x + n.width - 8} y={n.y + 12} textAnchor="end" className="pointer-events-none fill-fg-secondary text-[10px]">
                  ▸
                </text>
              ) : null}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function edgeStroke(kind: string): string {
  return kind === "cycle" ? "stroke-graph-cycle" : kind === "violation" ? "stroke-graph-violation" : kind === "contract" ? "stroke-graph-contract" : "stroke-graph-edge";
}
function edgeFill(kind: string): string {
  return kind === "cycle" ? "fill-graph-cycle" : kind === "violation" ? "fill-graph-violation" : kind === "contract" ? "fill-graph-contract" : "fill-graph-edge";
}
