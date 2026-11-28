/** Ego network of the finding's primary entity (FE-12) [POC]: neighbours on a circle, finding edges highlighted. */
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { apiGet, type Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { Skeleton } from "../../ui";

type EntityDetail = Schemas["EntityDetailOut"];

export function useEntity(analysisId: string, entityId: string | null | undefined) {
  return useQuery({
    queryKey: ["entity", analysisId, entityId],
    queryFn: () => apiGet<EntityDetail>(`/analyses/${analysisId}/entities/${encodeURIComponent(entityId ?? "")}`),
    enabled: Boolean(entityId),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

const label = (id: string) => id.replace(/^[a-z]+:/, "").split("/").slice(-1)[0] ?? id;

export function EgoGraph({ analysisId, entityId, edgeIds, members, onEntity }: { analysisId: string; entityId: string; edgeIds: string[]; members: string[]; onEntity: (id: string) => void }) {
  const { t } = useTranslation("finding-drawer");
  const entity = useEntity(analysisId, entityId);
  if (entity.isLoading) return <Skeleton className="h-48 w-full" />;
  if (!entity.data) return <p className="text-small text-fg-secondary">{t("graph.none")}</p>;
  const highlight = new Set(edgeIds);
  const memberSet = new Set(members);
  const neighbours = [...new Map(entity.data.neighbours.map((n) => [n.direction === "out" ? n.edge.target : n.edge.source, n])).entries()].slice(0, 16);
  if (!neighbours.length) return <p className="text-small text-fg-secondary">{t("graph.isolated")}</p>;
  const W = 480;
  const H = 220;
  const cx = W / 2;
  const cy = H / 2;
  const r = 85;
  const pos = new Map(neighbours.map(([id], i) => [id, { x: cx + Math.cos((2 * Math.PI * i) / neighbours.length - Math.PI / 2) * r * 2, y: cy + Math.sin((2 * Math.PI * i) / neighbours.length - Math.PI / 2) * r }]));
  const summary = t("graph.summary", { entity: label(entityId), count: neighbours.length, highlighted: neighbours.filter(([, n]) => highlight.has(n.edge.id)).map(([id]) => label(id)).join(", ") || "–" });
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={summary} className="h-auto w-full rounded-md bg-surface-subtle">
      {neighbours.map(([id, n]) => {
        const p = pos.get(id);
        if (!p) return null;
        const hot = highlight.has(n.edge.id);
        const [x1, y1, x2, y2] = n.direction === "out" ? [cx, cy, p.x, p.y] : [p.x, p.y, cx, cy];
        return <line key={`${id}-${n.edge.id}`} x1={x1} y1={y1} x2={x2} y2={y2} strokeWidth={hot ? 3 : 1} className={hot ? "stroke-graph-cycle" : "stroke-graph-edge opacity-60"} />;
      })}
      {neighbours.map(([id]) => {
        const p = pos.get(id);
        if (!p) return null;
        return (
          <g key={id} role="button" tabIndex={0} onClick={() => onEntity(id)} onKeyDown={(e) => e.key === "Enter" && onEntity(id)} className="cursor-pointer">
            <title>{id}</title>
            <circle cx={p.x} cy={p.y} r={7} className={cn(memberSet.has(id) ? "fill-graph-cycle" : "fill-graph-node")} />
            <text x={p.x} y={p.y - 11} textAnchor="middle" className="fill-fg text-[10px]">
              {label(id)}
            </text>
          </g>
        );
      })}
      <circle cx={cx} cy={cy} r={11} className="fill-accent-400 stroke-accent-500" strokeWidth={2} />
      <text x={cx} y={cy + 25} textAnchor="middle" className="fill-fg text-[11px] font-semibold">
        {label(entityId)}
      </text>
    </svg>
  );
}
