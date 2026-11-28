/**
 * Hotspots (FE-04): two treemaps over the same code layout (area = lines of code) – one coloured by how often a
 * file changed (change hotspots), one coloured by its complexity (complexity hotspots).
 */
import { useMemo } from "react";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { Card, CardHeader, EmptyState, ErrorState, LoadingState, PageHeader } from "../../ui";
import { squarify } from "./treemap";

type HotspotsView = Schemas["HotspotsView"];
type TreemapView = Schemas["TreemapView"];
type TreeNode = Schemas["TreemapNode"];
type Metric = "revisions" | "complexity";

const STEPS = ["opacity-10", "opacity-25", "opacity-45", "opacity-65", "opacity-90"];
const COMPLEXITY_LABEL = { ccn_sum: "cyclomatic complexity (sum)", nloc: "lines of code", indent_complexity: "indentation complexity" } as const;

export default function HotspotsPage() {
  const ctx = useAnalysisCtx();
  const hotspots = useView<HotspotsView>(ctx.analysisId, "view.hotspots", { retry: false });
  const treemap = useView<TreemapView>(ctx.analysisId, "view.treemap", { retry: false });
  if (hotspots.isLoading || treemap.isLoading) return <LoadingState rows={4} />;
  if (hotspots.error || !hotspots.data) return <ErrorState error={hotspots.error} onRetry={() => void hotspots.refetch()} />;
  const data = hotspots.data;
  const metricName = COMPLEXITY_LABEL[data.files.find((f) => f.complexityMetric)?.complexityMetric ?? "ccn_sum"];
  const complexitySentence =
    data.complexityFileShare !== null && data.complexityFileShare !== undefined && data.complexityShare
      ? `${formatPercent(data.complexityFileShare)} of the files hold ${formatPercent(data.complexityShare)} of the complexity.`
      : null;
  return (
    <div className="space-y-4">
      <PageHeader title="Hotspots" subtitle="Area = lines of code of a file · colour = intensity of the metric" />
      <Card>
        <CardHeader title="Change hotspots" subtitle={`How often each file changed in the last ${data.windowDays} days`} />
        <Statement text={data.paretoStatement} />
        {treemap.data ? <Treemap root={treemap.data.root} values={data.files.map((f) => [f.fileId, f.revisions])} metric="revisions" /> : <EmptyState title="No code layout available" />}
      </Card>
      <Card>
        <CardHeader title="Complexity hotspots" subtitle={`Complexity of each file (${metricName})`} />
        <Statement text={complexitySentence} />
        {treemap.data ? <Treemap root={treemap.data.root} values={data.files.map((f) => [f.fileId, f.complexity ?? null])} metric="complexity" /> : <EmptyState title="No code layout available" />}
      </Card>
    </div>
  );
}

function Statement({ text }: { text: string | null | undefined }) {
  if (!text) return null;
  return <p className="mb-3 rounded-md border-l-4 border-accent-400 bg-surface-subtle px-4 py-3 text-h3 text-fg">{text}</p>;
}

function Treemap({ root, values, metric }: { root: TreeNode; values: [string, number | null][]; metric: Metric }) {
  const byId = useMemo(() => new Map(values), [values]);
  const max = Math.max(1e-9, ...values.map(([, v]) => v ?? 0));
  const W = 1000;
  const H = 440;
  const modules = squarify(root.children.map((c) => ({ ...c, value: c.value })), { x: 0, y: 0, w: W, h: H });
  const label = metric === "revisions" ? "changes" : "complexity";
  const fill = metric === "revisions" ? "fill-severity-high" : "fill-brand-700";
  const top = [...values].filter(([, v]) => v !== null).sort((a, b) => (b[1] ?? 0) - (a[1] ?? 0)).slice(0, 5).map(([id]) => id.replace(/^file:/, ""));
  return (
    <div className="space-y-2">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Treemap by ${label}; highest: ${top.join(", ") || "–"}`} className="h-auto w-full">
        {modules.map((m) => {
          const header = m.h > 30 && m.w > 50 ? 16 : 0;
          const files = squarify(leaves(m), { x: m.x + 2, y: m.y + header + 2, w: Math.max(0, m.w - 4), h: Math.max(0, m.h - header - 4) });
          return (
            <g key={m.id}>
              <rect x={m.x} y={m.y} width={m.w} height={m.h} className="fill-surface-subtle stroke-border" />
              {header ? (
                <text x={m.x + 4} y={m.y + 12} className="fill-fg-secondary text-[11px] font-semibold">
                  {m.name}
                </text>
              ) : null}
              {files.map((f) => {
                const v = byId.get(f.id) ?? null;
                const step = v === null || v === 0 ? null : STEPS[Math.min(4, Math.floor((v / max) * 4.999))];
                return (
                  <g key={f.id}>
                    <title>{`${f.id.replace(/^file:/, "")} · ${formatNumber(f.value)} lines${v !== null ? ` · ${formatNumber(v)} ${label}` : ""}`}</title>
                    <rect x={f.x} y={f.y} width={f.w} height={f.h} className="fill-surface stroke-border" />
                    {step ? <rect x={f.x} y={f.y} width={f.w} height={f.h} className={cn("pointer-events-none", fill, step)} /> : null}
                    {f.w > 60 && f.h > 16 ? (
                      <text x={f.x + 3} y={f.y + 12} className="pointer-events-none fill-fg text-[10px]">
                        {f.name.length > f.w / 6 ? `${f.name.slice(0, Math.floor(f.w / 6) - 1)}…` : f.name}
                      </text>
                    ) : null}
                  </g>
                );
              })}
            </g>
          );
        })}
      </svg>
      <div className="flex items-center gap-2 text-caption text-fg-secondary">
        <span>few {label}</span>
        {STEPS.map((s) => (
          <span key={s} className="relative inline-block h-3 w-6 border border-border bg-surface">
            <span className={cn("absolute inset-0", fill.replace("fill-", "bg-"), s)} />
          </span>
        ))}
        <span>
          many {label} (max {formatNumber(max)})
        </span>
      </div>
    </div>
  );
}

/** Files below a module (nested directories flattened). */
function leaves(node: TreeNode): TreeNode[] {
  if (!node.children.length) return [node];
  return node.children.flatMap(leaves);
}
