/** Mini architecture map (FE-02, Abschnitt 29 Punkt 5): module graph with cycle/violation edges in red. */
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import type { Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { useView } from "../../lib/queries";
import { Card, CardHeader, Skeleton } from "../../ui";

type Graph = Schemas["GraphView"];

export function MiniMap({ analysisId, viewKey }: { analysisId: string; viewKey: string | null | undefined }) {
  const { t } = useTranslation("overview");
  const graph = useView<Graph>(analysisId, viewKey ?? "", { enabled: Boolean(viewKey) });
  const data = graph.data;
  const problems = data?.edges.filter((e) => e.cssClass === "cycle" || e.cssClass === "violation").length ?? 0;
  return (
    <Card data-tour="map">
      <CardHeader
        title={t("map.title")}
        subtitle={data ? t("map.subtitle", { modules: data.nodes.length, problems }) : undefined}
        actions={
          <Link to="architecture" className="text-small font-semibold text-link hover:underline">
            {t("map.open")}
          </Link>
        }
      />
      {graph.isLoading ? <Skeleton className="h-40 w-full" /> : null}
      {!viewKey || graph.error || (data && !data.nodes.length) ? <p className="text-small text-fg-secondary">{t("map.empty")}</p> : null}
      {data && data.nodes.length ? <GraphSvg graph={data} /> : null}
    </Card>
  );
}

function GraphSvg({ graph }: { graph: Graph }) {
  const { t } = useTranslation("overview");
  const pad = 12;
  const nodes = graph.nodes.slice(0, 60);
  const xs = nodes.map((n) => n.x + n.width / 2);
  const ys = nodes.map((n) => n.y + n.height / 2);
  const minX = Math.min(...xs);
  const minY = Math.min(...ys);
  const w = Math.max(...xs) - minX || 1;
  const h = Math.max(...ys) - minY || 1;
  const W = 320;
  const H = Math.max(120, Math.min(200, (W * h) / w));
  const pos = new Map(nodes.map((n, i) => [n.id, { x: pad + (((xs[i] ?? 0) - minX) / w) * (W - 2 * pad), y: pad + (((ys[i] ?? 0) - minY) / h) * (H - 2 * pad) }]));
  const maxSize = Math.max(1, ...nodes.map((n) => n.size));
  const summary = t("map.summary", {
    modules: nodes.length,
    edges: graph.edges.length,
    problems: graph.edges.filter((e) => e.cssClass !== "normal").map((e) => `${e.source} → ${e.target}`).join(", ") || "–",
  });
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={summary} className="h-auto w-full">
      <defs>
        <marker id="mini-arrow" viewBox="0 0 6 6" refX="5" refY="3" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
          <path d="M0,0 L6,3 L0,6 z" className="fill-graph-edge" />
        </marker>
      </defs>
      {graph.edges.map((e) => {
        const a = pos.get(e.source);
        const b = pos.get(e.target);
        if (!a || !b) return null;
        const bad = e.cssClass === "cycle" || e.cssClass === "violation";
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        // Slight curve so that A→B and B→A of a cycle stay distinguishable.
        const cx = (a.x + b.x) / 2 - dy * 0.15;
        const cy = (a.y + b.y) / 2 + dx * 0.15;
        return (
          <path
            key={e.id}
            d={`M${a.x},${a.y} Q${cx},${cy} ${b.x},${b.y}`}
            fill="none"
            markerEnd="url(#mini-arrow)"
            strokeWidth={bad ? 2 : 1}
            className={cn(bad ? (e.cssClass === "cycle" ? "stroke-graph-cycle" : "stroke-graph-violation") : "stroke-graph-edge opacity-60")}
          />
        );
      })}
      {nodes.map((n) => {
        const p = pos.get(n.id);
        if (!p) return null;
        const r = 4 + 6 * Math.sqrt(n.size / maxSize);
        return (
          <g key={n.id}>
            <circle cx={p.x} cy={p.y} r={r} className="fill-graph-node stroke-surface" strokeWidth={1.5} />
            <text x={p.x} y={p.y + r + 9} textAnchor="middle" className="fill-fg-secondary text-[9px]">
              {n.label}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
