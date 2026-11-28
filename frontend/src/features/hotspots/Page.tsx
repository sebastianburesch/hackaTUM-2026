import { useMemo } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatDate, formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Badge, Card, CardHeader, CandidateBadge, DataTable, EmptyState, ErrorState, LoadingState, PageHeader, type Column } from "../../ui";
import { squarify } from "./treemap";

type HotspotsView = Schemas["HotspotsView"];
type Hotspot = Schemas["Hotspot"];
type TreemapView = Schemas["TreemapView"];
type TreeNode = Schemas["TreemapNode"];
type ColorMetric = "hotspotScore" | "complexity" | "revisions";
const COLOR_METRICS: ColorMetric[] = ["hotspotScore", "complexity", "revisions"];
const STEPS = ["opacity-15", "opacity-30", "opacity-50", "opacity-70", "opacity-90"];
const fileName = (id: string) => id.replace(/^file:/, "").split("/").slice(-1)[0] ?? id;

/** `/hotspots` (FE-04): treemap with selectable colour metric, ranked table, Pareto statement, calibration card. */
export default function HotspotsPage() {
  const { t } = useTranslation("hotspots");
  const ctx = useAnalysisCtx();
  const hotspots = useView<HotspotsView>(ctx.analysisId, "view.hotspots", { retry: false });
  const treemap = useView<TreemapView>(ctx.analysisId, "view.treemap", { retry: false });
  const [{ color }, set] = useUrlState(["color"] as const);
  const metric = (COLOR_METRICS.includes(color as ColorMetric) ? color : "hotspotScore") as ColorMetric;

  if (hotspots.isLoading) return <LoadingState rows={4} />;
  if (hotspots.error || !hotspots.data) return <ErrorState error={hotspots.error} onRetry={() => void hotspots.refetch()} />;
  const data = hotspots.data;

  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={data.paretoStatement ?? t("subtitle")} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader
            title={t("treemap.title")}
            subtitle={t("treemap.subtitle")}
            actions={
              <label className="inline-flex items-center gap-2 text-small text-fg">
                {t("treemap.color")}
                <select value={metric} onChange={(e) => set({ color: e.target.value === "hotspotScore" ? null : e.target.value }, { replace: true })} className="h-8 rounded-sm border border-border bg-surface px-2">
                  {COLOR_METRICS.map((m) => (
                    <option key={m} value={m}>
                      {t(`metric.${m}`)}
                    </option>
                  ))}
                </select>
              </label>
            }
          />
          {treemap.data ? <Treemap root={treemap.data.root} hotspots={data.hotspots} metric={metric} /> : treemap.isLoading ? <LoadingState rows={2} /> : <EmptyState title={t("treemap.empty")} />}
        </Card>
        <CalibrationCard calibration={data.calibration} />
      </div>
      <Card>
        <CardHeader title={t("table.title")} subtitle={t("table.subtitle", { count: data.hotspots.length })} />
        <HotspotTable rows={data.hotspots} />
      </Card>
    </div>
  );
}

function Treemap({ root, hotspots, metric }: { root: TreeNode; hotspots: Hotspot[]; metric: ColorMetric }) {
  const { t } = useTranslation("hotspots");
  const drawer = useDrawerState();
  const byId = useMemo(() => new Map(hotspots.map((h) => [h.fileId, h])), [hotspots]);
  const max = Math.max(1e-9, ...hotspots.map((h) => h[metric]));
  const W = 800;
  const H = 420;
  const modules = squarify(root.children.map((c) => ({ ...c, value: c.value })), { x: 0, y: 0, w: W, h: H });
  const top = [...hotspots].sort((a, b) => a.rank - b.rank).slice(0, 5).map((h) => fileName(h.fileId));
  return (
    <div className="space-y-2">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("treemap.summary", { files: top.join(", ") || "–" })} className="h-auto w-full">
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
                const h = byId.get(f.id);
                const v = h ? h[metric] : null;
                const step = v === null ? null : STEPS[Math.min(4, Math.floor((v / max) * 4.999))];
                return (
                  <g key={f.id} role="button" tabIndex={0} className="cursor-pointer" onClick={() => drawer.openEntity(f.id)} onKeyDown={(e) => e.key === "Enter" && drawer.openEntity(f.id)}>
                    <title>{`${f.name} · ${t("treemap.loc", { loc: f.value })}${v !== null ? ` · ${t(`metric.${metric}`)} ${formatNumber(v, metric === "hotspotScore" ? 2 : 0)}` : ""}`}</title>
                    <rect x={f.x} y={f.y} width={f.w} height={f.h} className="fill-surface stroke-border" />
                    {step ? <rect x={f.x} y={f.y} width={f.w} height={f.h} className={cn("pointer-events-none fill-severity-high", step)} /> : null}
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
      <p className="text-caption text-fg-secondary">{t("treemap.whatDoISee", { metric: t(`metric.${metric}`) })}</p>
    </div>
  );
}

/** Files below a module (nested directories flattened). */
function leaves(node: TreeNode): TreeNode[] {
  if (!node.children.length) return [node];
  return node.children.flatMap(leaves);
}

function HotspotTable({ rows }: { rows: Hotspot[] }) {
  const { t } = useTranslation("hotspots");
  const drawer = useDrawerState();
  const columns: Column<Hotspot>[] = [
    { key: "rank", header: t("table.rank"), render: (r) => r.rank, sortValue: (r) => r.rank, align: "right", width: "4rem" },
    {
      key: "file",
      header: t("table.file"),
      render: (r) => (
        <span className="inline-flex items-center gap-2">
          <span className="font-mono text-small" title={r.fileId}>
            {r.fileId.replace(/^file:/, "")}
          </span>
          {r.isCandidate ? <CandidateBadge /> : null}
        </span>
      ),
      sortValue: (r) => r.fileId,
    },
    { key: "score", header: t("metric.hotspotScore"), render: (r) => formatNumber(r.hotspotScore, 2), sortValue: (r) => r.hotspotScore, align: "right" },
    { key: "revisions", header: t("metric.revisions"), render: (r) => r.revisions, sortValue: (r) => r.revisions, align: "right" },
    { key: "complexity", header: t("metric.complexity"), render: (r) => `${formatNumber(r.complexity)} (${t(`complexityMetric.${r.complexityMetric}`)})`, sortValue: (r) => r.complexity, align: "right" },
    { key: "churn", header: t("table.churn"), render: (r) => formatPercent(r.relativeChurn), sortValue: (r) => r.relativeChurn ?? -1, align: "right" },
    {
      key: "tests",
      header: t("table.tests"),
      render: (r) => (r.hasTests === null ? "–" : r.hasTests ? <Badge tone="success">{t("table.yes")}</Badge> : <Badge tone="warning">{t("table.no")}</Badge>),
      sortValue: (r) => (r.hasTests ? 1 : 0),
    },
  ];
  return <DataTable rows={rows} columns={columns} rowKey={(r) => r.fileId} caption={t("table.title")} defaultSort={{ key: "rank", dir: "asc" }} onRowClick={(r) => drawer.openEntity(r.fileId)} />;
}

function CalibrationCard({ calibration }: { calibration: Schemas["Calibration"] | null }) {
  const { t } = useTranslation("hotspots");
  const c = calibration as (Schemas["Calibration"] & { precisionAt10?: number | null }) | null;
  return (
    <Card>
      <CardHeader title={t("calibration.title")} subtitle={t("calibration.subtitle")} />
      {!c ? (
        <p className="text-small text-fg-secondary">{t("calibration.none")}</p>
      ) : (
        <div className="space-y-3">
          <dl className="grid grid-cols-3 gap-2">
            <Kpi label={t("calibration.precision")} value={formatPercent(c.precisionAt10 ?? null)} />
            <Kpi label={t("calibration.lift")} value={c.lift === null ? "–" : `${formatNumber(c.lift, 1)}×`} />
            <Kpi label={t("calibration.rho")} value={formatNumber(c.spearmanRho, 2)} />
          </dl>
          {c.lift === null && c.precisionAt10 == null ? <p className="text-small text-warning-text">{t("calibration.insufficient", { count: c.bugfixCommitsInTestWindow })}</p> : null}
          <p className="text-small text-fg-secondary">
            {t("calibration.explain", {
              train: `${formatDate(c.trainWindow[0])} – ${formatDate(c.trainWindow[1])}`,
              test: `${formatDate(c.testWindow[0])} – ${formatDate(c.testWindow[1])}`,
              files: c.filesConsidered,
              fixes: c.bugfixCommitsInTestWindow,
            })}
          </p>
          {c.spearmanP !== null ? <p className="text-caption text-fg-secondary">{t("calibration.p", { p: formatNumber(c.spearmanP, 3) })}</p> : null}
        </div>
      )}
    </Card>
  );
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md bg-surface-subtle p-2">
      <dt className="text-caption text-fg-secondary">{label}</dt>
      <dd className="text-h3 text-fg tabular-nums">{value}</dd>
    </div>
  );
}
