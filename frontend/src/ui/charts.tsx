/**
 * ChartFrame – ECharts wrapper themed from the design tokens, with a text summary for screen readers and a
 * "Was sehe ich?" hint (Abschnitt 28.6, 30). Specialised charts belong to the features; they pass an option.
 * Sparkline – tiny SVG trend line.
 */
import type { EChartsOption } from "echarts";
import { HelpCircle } from "lucide-react";
import { useEffect, useMemo, useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { cn } from "../lib/cn";
import { token, useTheme } from "../lib/theme";
import { Card, CardHeader } from "./primitives";

export function chartPalette(): string[] {
  return [1, 2, 3, 4, 5, 6].map((i) => token(`chart-${i}`));
}

export function ChartFrame({ title, subtitle, option, summary, explanation, height = 280, actions }: {
  title: ReactNode;
  subtitle?: ReactNode;
  option: EChartsOption;
  summary: string;
  explanation?: ReactNode;
  height?: number;
  actions?: ReactNode;
}) {
  const { t } = useTranslation();
  const ref = useRef<HTMLDivElement>(null);
  const [theme] = useTheme();

  useEffect(() => {
    const element = ref.current;
    if (!element) return undefined;
    let disposed = false;
    let chart: { setOption: (o: EChartsOption) => void; dispose: () => void; resize: () => void } | undefined;
    void import("echarts").then((echarts) => {
      if (disposed) return;
      chart = echarts.init(element, undefined, { renderer: "svg" });
      chart.setOption({
        color: chartPalette(),
        textStyle: { fontFamily: token("font-sans") || "Inter", color: token("text-secondary") },
        grid: { left: 48, right: 16, top: 24, bottom: 32 },
        ...option,
      });
    });
    const observer = new ResizeObserver(() => chart?.resize());
    observer.observe(element);
    return () => {
      disposed = true;
      observer.disconnect();
      chart?.dispose();
    };
  }, [option, theme]);

  return (
    <Card>
      <CardHeader
        title={title}
        subtitle={subtitle}
        actions={
          <>
            {actions}
            {explanation ? (
              <span className="inline-flex items-center gap-1 text-caption text-fg-secondary" title={typeof explanation === "string" ? explanation : undefined}>
                <HelpCircle aria-hidden className="size-4" />
                {t("chart.whatDoISee")}
              </span>
            ) : null}
          </>
        }
      />
      <div ref={ref} role="img" aria-label={summary} style={{ height }} />
      <p className="sr-only">
        {t("chart.summary")}: {summary}
      </p>
    </Card>
  );
}

export function Sparkline({ values, width = 96, height = 28, className, label }: { values: (number | null)[]; width?: number; height?: number; className?: string; label?: string }) {
  const defined = values.filter((v): v is number => v !== null);
  if (defined.length < 2) return <span className={cn("inline-block text-caption text-fg-secondary", className)}>–</span>;
  const min = Math.min(...defined);
  const max = Math.max(...defined);
  const span = max - min || 1;
  const step = width / (values.length - 1);
  const points = values
    .map((v, i) => (v === null ? null : `${(i * step).toFixed(1)},${(height - ((v - min) / span) * (height - 4) - 2).toFixed(1)}`))
    .filter(Boolean)
    .join(" ");
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label} className={cn("text-chart-1", className)}>
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

export interface SeriesPoint {
  date: string;
  value: number | null;
}

export interface TimeSeries {
  name: string;
  points: SeriesPoint[];
  color?: string;
}

/**
 * Clean time-series line chart: light grid, no legend for a single series, gaps for missing values (never 0),
 * an optional dashed marker line (e.g. the AI-era cutoff).
 */
export function TimeSeriesChart({
  title,
  subtitle,
  series,
  unit,
  yMin,
  yMax,
  marker,
  height = 240,
  actions,
  valueDigits = 0,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  series: TimeSeries[];
  unit?: string;
  yMin?: number;
  yMax?: number;
  marker?: { date: string; label: string } | null;
  height?: number;
  actions?: ReactNode;
  valueDigits?: number;
}) {
  const palette = chartPalette();
  const defined = series.flatMap((s) => s.points.filter((p) => p.value !== null));
  const option = useMemo<EChartsOption>(
    () => ({
      grid: { left: 44, right: 16, top: 16, bottom: series.length > 1 ? 52 : 28, containLabel: false },
      tooltip: {
        trigger: "axis",
        valueFormatter: (v: unknown) => (typeof v === "number" ? `${v.toFixed(valueDigits)}${unit ?? ""}` : "–"),
      },
      legend: series.length > 1 ? { bottom: 0, icon: "roundRect", itemWidth: 12, itemHeight: 4, textStyle: { color: token("text-secondary") } } : undefined,
      xAxis: { type: "time", axisLine: { lineStyle: { color: token("border") } }, axisLabel: { color: token("text-secondary"), hideOverlap: true }, splitLine: { show: false } },
      yAxis: {
        type: "value",
        min: yMin,
        max: yMax,
        axisLabel: { color: token("text-secondary"), formatter: (v: number) => `${v}${unit ?? ""}` },
        splitLine: { lineStyle: { color: token("border"), type: "dashed", opacity: 0.6 } },
      },
      series: series.map((s, i) => ({
        name: s.name,
        type: "line" as const,
        smooth: 0.25,
        showSymbol: s.points.length <= 16,
        symbolSize: 6,
        connectNulls: false,
        lineStyle: { width: 2.5 },
        itemStyle: { color: s.color ?? palette[i % palette.length] },
        data: s.points.map((p) => [p.date, p.value]),
        markLine:
          i === 0 && marker
            ? { symbol: "none", silent: true, lineStyle: { type: "dashed", color: token("text-secondary") }, label: { formatter: marker.label, color: token("text-secondary") }, data: [{ xAxis: marker.date }] }
            : undefined,
      })),
    }),
    [series, unit, yMin, yMax, marker, palette, valueDigits],
  );
  const summary = series.map((s) => {
    const values = s.points.filter((p) => p.value !== null);
    const first = values[0]?.value;
    const last = values[values.length - 1]?.value;
    return `${s.name}: ${first ?? "–"} → ${last ?? "–"}`;
  }).join("; ");
  if (defined.length < 2) {
    return (
      <Card>
        <CardHeader title={title} subtitle={subtitle} actions={actions} />
        <p className="py-10 text-center text-small text-fg-secondary">Not enough analysed snapshots for a trend yet.</p>
      </Card>
    );
  }
  return <ChartFrame title={title} subtitle={subtitle} option={option} summary={summary} height={height} actions={actions} />;
}
