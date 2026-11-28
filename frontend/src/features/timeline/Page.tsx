import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useAnalysisCtx } from "../../app/analysis-context";
import { apiGet, type Schemas } from "../../lib/api";
import { formatDate, formatNumber, formatSigned, shortSha } from "../../lib/format";
import { useView } from "../../lib/queries";
import { useUrlState } from "../../lib/url-state";
import { Badge, Card, CardHeader, ChartFrame, DataTable, EmptyState, ErrorState, LoadingState, PageHeader, type Column } from "../../ui";

type TimelineView = Schemas["TimelineView"];
type Series = Schemas["TimelineSeries"];
type Drift = Schemas["MetricDrift"];
type ModuleDrift = Schemas["ModuleDrift"];
type AnalysisSummary = Schemas["AnalysisSummaryOut"];
interface TimelineEvent {
  date: string;
  kind: string;
  label: string;
}

const DRIFT_TONE: Record<Drift["status"], "success" | "danger" | "neutral" | "info" | "warning"> = {
  good: "success",
  bad: "danger",
  neutral: "neutral",
  within: "info",
  emerging_good: "success",
  emerging_bad: "warning",
  insufficient_data: "neutral",
};

/** dd.mm.yyyy → ISO date (the backend label of the cut-off). */
export function parseCutoff(label: string | null | undefined): string | null {
  const m = label ? /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(label) : null;
  return m ? `${m[3]}-${m[2]}-${m[1]}T00:00:00Z` : null;
}

/** `/timeline` (FE-08): multi-metric history with markers and baseline band, drift status, module drift, API stability. */
export default function TimelinePage() {
  const { t } = useTranslation("timeline");
  const ctx = useAnalysisCtx();
  const view = useView<TimelineView>(ctx.analysisId, "view.timeline", { retry: false });
  const events = useQuery({
    queryKey: ["timeline-events", ctx.analysisId],
    queryFn: () => apiGet<{ events: TimelineEvent[] }>(`/analyses/${ctx.analysisId}/timeline`),
    retry: false,
    staleTime: Number.POSITIVE_INFINITY,
  });
  const analyses = useQuery({ queryKey: ["project-analyses", ctx.projectId], queryFn: () => apiGet<AnalysisSummary[]>(`/projects/${ctx.projectId}/analyses`), retry: false });
  const [{ metrics }, set] = useUrlState(["metrics"] as const);

  if (view.isLoading) return <LoadingState rows={4} />;
  if (view.error || !view.data) return <ErrorState error={view.error} onRetry={() => void view.refetch()} />;
  const data = view.data;
  const available = data.series.map((s) => s.metricId);
  const selected = metrics ? metrics.split(",").filter((m) => available.includes(m)) : available.slice(0, 2);
  const markers = events.data?.events ?? (parseCutoff(data.cutoffLabel) ? [{ date: parseCutoff(data.cutoffLabel) ?? "", kind: "cutoff", label: data.cutoffLabel ?? "" }] : []);

  const toggle = (metric: string) => {
    const next = selected.includes(metric) ? selected.filter((m) => m !== metric) : [...selected, metric];
    set({ metrics: next.join(",") || null }, { replace: true });
  };

  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={data.cutoffLabel ? t("subtitle", { cutoff: data.cutoffLabel }) : t("subtitleNoCutoff")} />
      {data.series.length ? (
        <>
          <div className="flex flex-wrap gap-2" role="group" aria-label={t("metrics")}>
            {available.map((m) => (
              <button
                key={m}
                type="button"
                aria-pressed={selected.includes(m)}
                onClick={() => toggle(m)}
                className={`rounded-full border px-3 py-1 text-small ${selected.includes(m) ? "border-accent-500 bg-accent-400 text-brand-900" : "border-border text-fg-secondary"}`}
              >
                {t(`metric.${m}`, { defaultValue: m })}
              </button>
            ))}
          </div>
          <MetricChart series={data.series.filter((s) => selected.includes(s.metricId))} drift={data.drift} markers={markers} />
        </>
      ) : (
        <EmptyState title={t("noSeries")} body={t("noSeriesBody")} />
      )}
      {data.scoreSeries ? <ScoreChart series={data.scoreSeries} markers={markers} /> : null}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <DriftCard drift={data.drift} cutoff={data.cutoffLabel} />
        <ApiCard stability={data.apiStability} />
      </div>
      <ModuleDriftCard rows={data.moduleDrift} />
      <SnapshotList series={data.scoreSeries ?? data.series[0] ?? null} analyses={analyses.data ?? []} />
    </div>
  );
}

function markLine(markers: TimelineEvent[]) {
  return {
    symbol: "none",
    silent: true,
    label: { formatter: (p: { name?: string }) => p.name ?? "", position: "insideEndTop" as const },
    data: markers.map((m) => ({ name: m.label, xAxis: m.date })),
  };
}

function MetricChart({ series, drift, markers }: { series: Series[]; drift: Drift[]; markers: TimelineEvent[] }) {
  const { t } = useTranslation("timeline");
  const option = useMemo<EChartsOption>(() => {
    const cutoff = markers.find((m) => m.kind === "cutoff")?.date;
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      grid: { left: 56, right: 24, top: 24, bottom: 56 },
      xAxis: { type: "time" },
      yAxis: series.map((s, i) => ({ type: "value" as const, name: t(`metric.${s.metricId}`, { defaultValue: s.metricId }), position: i === 0 ? ("left" as const) : ("right" as const), show: i < 2 })),
      series: series.map((s, i) => {
        const band = drift.find((d) => d.metricId === s.metricId)?.band;
        return {
          name: t(`metric.${s.metricId}`, { defaultValue: s.metricId }),
          type: "line" as const,
          yAxisIndex: Math.min(i, 1),
          showSymbol: true,
          data: s.points.map((p) => [p.date, p.value]),
          markLine: i === 0 ? markLine(markers) : undefined,
          markArea:
            band && cutoff
              ? { silent: true, itemStyle: { opacity: 0.12 }, data: [[{ yAxis: band.lower, xAxis: "min" }, { yAxis: band.upper, xAxis: cutoff }]] }
              : undefined,
        };
      }),
    } as EChartsOption;
  }, [series, drift, markers, t]);
  const summary = series
    .map((s) => {
      const first = s.points[0];
      const last = s.points[s.points.length - 1];
      return `${t(`metric.${s.metricId}`, { defaultValue: s.metricId })}: ${formatNumber(first?.value ?? null)} (${formatDate(first?.date)}) → ${formatNumber(last?.value ?? null)} (${formatDate(last?.date)})`;
    })
    .join("; ");
  return <ChartFrame title={t("chart.title")} subtitle={t("chart.subtitle")} option={option} summary={summary || t("noSeries")} explanation={t("chart.explain")} height={320} />;
}

function ScoreChart({ series, markers }: { series: Series; markers: TimelineEvent[] }) {
  const { t } = useTranslation("timeline");
  const option = useMemo<EChartsOption>(
    () =>
      ({
        tooltip: { trigger: "axis" },
        xAxis: { type: "time" },
        yAxis: { type: "value", min: 0, max: 100 },
        series: [{ name: t("score.title"), type: "line", step: "end", data: series.points.map((p) => [p.date, p.value]), markLine: markLine(markers) }],
      }) as EChartsOption,
    [series, markers, t],
  );
  const last = series.points[series.points.length - 1];
  return <ChartFrame title={t("score.title")} option={option} summary={t("score.summary", { count: series.points.length, value: formatNumber(last?.value ?? null) })} height={220} />;
}

function DriftCard({ drift, cutoff }: { drift: Drift[]; cutoff: string | null }) {
  const { t } = useTranslation("timeline");
  return (
    <Card>
      <CardHeader title={t("drift.title")} subtitle={cutoff ? t("drift.subtitle", { cutoff }) : undefined} />
      {drift.length ? (
        <table className="w-full text-small">
          <thead>
            <tr className="text-left text-caption text-fg-secondary">
              <th className="font-normal">{t("drift.metric")}</th>
              <th className="font-normal">{t("drift.status")}</th>
              <th className="text-right font-normal">{t("drift.band")}</th>
              <th className="text-right font-normal">{t("drift.delta")}</th>
            </tr>
          </thead>
          <tbody>
            {drift.map((d) => (
              <tr key={d.metricId} className="border-t border-border">
                <td className="py-1">{t(`metric.${d.metricId}`, { defaultValue: d.metricId })}</td>
                <td>
                  <Badge tone={DRIFT_TONE[d.status]}>
                    {t(`drift.s.${d.status}`)}
                    {d.sustained ? ` · ${t("drift.sustained")}` : ""}
                  </Badge>
                  {d.confidence === "reduced" ? <span className="ml-1 text-caption text-fg-secondary">{t("drift.reduced")}</span> : null}
                </td>
                <td className="text-right tabular-nums text-caption">{d.band ? `${formatNumber(d.band.lower, 1)} – ${formatNumber(d.band.upper, 1)}` : "–"}</td>
                <td className="text-right tabular-nums">{formatSigned(d.deltaVsBaseline, 1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="text-small text-fg-secondary">{t("none")}</p>
      )}
    </Card>
  );
}

function ApiCard({ stability }: { stability: Schemas["ApiStability"] | null }) {
  const { t } = useTranslation("timeline");
  return (
    <Card>
      <CardHeader title={t("api.title")} subtitle={t("api.subtitle")} />
      {stability && (stability.added.length || stability.removed.length) ? (
        <div className="grid grid-cols-2 gap-3 text-small">
          <div>
            <p className="text-caption text-success-text">{t("api.added", { count: stability.added.length })}</p>
            <ul className="mt-1 space-y-0.5 font-mono text-caption">
              {stability.added.slice(0, 15).map((e) => (
                <li key={e}>+ {e.replace(/^endpoint:/, "")}</li>
              ))}
            </ul>
          </div>
          <div>
            <p className="text-caption text-danger-text">{t("api.removed", { count: stability.removed.length })}</p>
            <ul className="mt-1 space-y-0.5 font-mono text-caption">
              {stability.removed.slice(0, 15).map((e) => (
                <li key={e}>− {e.replace(/^endpoint:/, "")}</li>
              ))}
            </ul>
          </div>
        </div>
      ) : (
        <p className="text-small text-fg-secondary">{t("api.stable")}</p>
      )}
    </Card>
  );
}

function ModuleDriftCard({ rows }: { rows: ModuleDrift[] }) {
  const { t } = useTranslation("timeline");
  const columns: Column<ModuleDrift>[] = [
    { key: "module", header: t("modules.module"), render: (r) => r.moduleId.replace(/^module:/, ""), sortValue: (r) => r.moduleId },
    { key: "metric", header: t("drift.metric"), render: (r) => t(`metric.${r.metricId}`, { defaultValue: r.metricId }), sortValue: (r) => r.metricId },
    { key: "before", header: t("modules.before"), render: (r) => formatNumber(r.before, 1), sortValue: (r) => r.before ?? -1, align: "right" },
    { key: "after", header: t("modules.after"), render: (r) => formatNumber(r.after, 1), sortValue: (r) => r.after ?? -1, align: "right" },
    { key: "delta", header: t("drift.delta"), render: (r) => formatSigned(r.delta, 1), sortValue: (r) => Math.abs(r.delta ?? 0), align: "right" },
  ];
  return (
    <Card>
      <CardHeader title={t("modules.title")} subtitle={t("modules.subtitle")} />
      {rows.length ? <DataTable rows={rows} columns={columns} rowKey={(r) => `${r.moduleId}:${r.metricId}`} caption={t("modules.title")} defaultSort={{ key: "delta", dir: "desc" }} /> : <p className="text-small text-fg-secondary">{t("none")}</p>}
    </Card>
  );
}

/** Points of the history with "Analyse öffnen" / "Mit HEAD vergleichen" (the chart itself stays a pure picture). */
function SnapshotList({ series, analyses }: { series: Series | null; analyses: AnalysisSummary[] }) {
  const { t } = useTranslation("timeline");
  const ctx = useAnalysisCtx();
  if (!series?.points.length) return null;
  const head = ctx.analysis.commitSha;
  const bySha = new Map(analyses.filter((a) => a.status === "succeeded" && a.commitSha).map((a) => [a.commitSha ?? "", a]));
  return (
    <Card>
      <CardHeader title={t("points.title")} subtitle={t("points.subtitle")} />
      <ul className="divide-y divide-border">
        {[...series.points].reverse().map((p) => {
          const analysis = bySha.get(p.snapshotSha);
          return (
            <li key={p.snapshotSha} className="flex flex-wrap items-center gap-3 py-1.5 text-small">
              <span className="w-28 text-fg-secondary">{formatDate(p.date)}</span>
              <code className="font-mono text-caption">{shortSha(p.snapshotSha)}</code>
              <span className="tabular-nums text-fg">{formatNumber(p.value, 1)}</span>
              <span className="ml-auto flex gap-3">
                {analysis ? (
                  <Link to={`/projects/${ctx.projectId}/a/${analysis.id}`} className="text-link hover:underline">
                    {t("points.open")}
                  </Link>
                ) : null}
                {head && p.snapshotSha !== head ? (
                  <Link to={`/projects/${ctx.projectId}/compare?base=${p.snapshotSha}&head=${head}`} className="text-link hover:underline">
                    {t("points.compare")}
                  </Link>
                ) : (
                  <span className="text-caption text-fg-secondary">{t("points.head")}</span>
                )}
              </span>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
