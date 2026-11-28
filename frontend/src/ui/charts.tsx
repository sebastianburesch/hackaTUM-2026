/**
 * ChartFrame – ECharts wrapper themed from the design tokens, with a text summary for screen readers and a
 * "Was sehe ich?" hint (Abschnitt 28.6, 30). Specialised charts belong to the features; they pass an option.
 * Sparkline – tiny SVG trend line.
 */
import type { EChartsOption } from "echarts";
import { HelpCircle } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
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
