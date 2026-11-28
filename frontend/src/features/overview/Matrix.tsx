/** Small impact/effort matrix (FE-02 Punkt 4): measures as points, quadrants labelled, never colour alone. */
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import type { Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatNumber } from "../../lib/format";

type Point = Schemas["MatrixPoint"];

const QUADRANT_CLASS: Record<Point["quadrant"], string> = {
  quick_win: "fill-success-text",
  big_project: "fill-info-text",
  fill_in: "fill-fg-secondary",
  thankless: "fill-warning-text",
};

export function ImpactEffortMatrix({ points }: { points: Point[] }) {
  const { t } = useTranslation("overview");
  if (!points.length) return <p className="text-small text-fg-secondary">{t("noPlan")}</p>;
  const W = 420;
  const H = 180;
  const pad = 28;
  const maxE = Math.max(1, ...points.map((p) => p.effortPoints));
  const maxI = Math.max(1, ...points.map((p) => p.impact));
  const x = (e: number) => pad + (e / maxE) * (W - 2 * pad);
  const y = (i: number) => H - pad - (i / maxI) * (H - 2 * pad);
  const summary = points.map((p, i) => `${i + 1}: ${t(`matrix.q.${p.quadrant}`)} (${formatNumber(p.impact, 1)} / ${formatNumber(p.effortPoints, 1)})`).join("; ");
  return (
    <div className="space-y-2">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${t("matrix.title")}: ${summary}`} className="h-auto w-full max-w-xl">
        <line x1={W / 2} x2={W / 2} y1={pad / 2} y2={H - pad} className="stroke-chart-grid" strokeDasharray="3 3" />
        <line x1={pad} x2={W - pad / 2} y1={H / 2} y2={H / 2} className="stroke-chart-grid" strokeDasharray="3 3" />
        <line x1={pad} x2={W - pad / 2} y1={H - pad} y2={H - pad} className="stroke-chart-axis" />
        <line x1={pad} x2={pad} y1={pad / 2} y2={H - pad} className="stroke-chart-axis" />
        <text x={pad + 4} y={pad} className="fill-fg-secondary text-[10px]">
          {t("matrix.q.quick_win")}
        </text>
        <text x={W - pad} y={pad} textAnchor="end" className="fill-fg-secondary text-[10px]">
          {t("matrix.q.big_project")}
        </text>
        <text x={pad + 4} y={H - pad - 6} className="fill-fg-secondary text-[10px]">
          {t("matrix.q.fill_in")}
        </text>
        <text x={W - pad} y={H - pad - 6} textAnchor="end" className="fill-fg-secondary text-[10px]">
          {t("matrix.q.thankless")}
        </text>
        <text x={W / 2} y={H - 6} textAnchor="middle" className="fill-fg-secondary text-[10px]">
          {t("matrix.effort")}
        </text>
        <text x={10} y={H / 2} textAnchor="middle" transform={`rotate(-90 10 ${H / 2})`} className="fill-fg-secondary text-[10px]">
          {t("matrix.impact")}
        </text>
        {points.map((p, i) => (
          <g key={p.measureId}>
            <circle cx={x(p.effortPoints)} cy={y(p.impact)} r={9} className={cn(QUADRANT_CLASS[p.quadrant])} />
            <text x={x(p.effortPoints)} y={y(p.impact) + 3.5} textAnchor="middle" className="fill-surface text-[10px] font-semibold">
              {i + 1}
            </text>
          </g>
        ))}
      </svg>
      <Link to="plan" className="text-caption font-semibold text-link hover:underline">
        {t("toPlan")}
      </Link>
    </div>
  );
}
