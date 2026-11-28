/**
 * Grade, trend, dimension, severity, impact, effort, provenance, candidate and coverage indicators.
 * Never colour alone: grades always show the letter, severities an icon and text (Abschnitt 28.8).
 */
import { AlertOctagon, AlertTriangle, ArrowDownRight, ArrowRight, ArrowUpRight, Bot, FileText, Info, Minus, ShieldAlert, Sparkles } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { DimensionScore, Effort, Grade, GradeImpact, Severity } from "../lib/api";
import { cn } from "../lib/cn";
import { formatNumber, formatPercent, formatSigned } from "../lib/format";
import { Badge } from "./primitives";

const gradeClass: Record<Grade, string> = {
  A: "bg-grade-a-bg text-grade-a border-grade-a",
  B: "bg-grade-b-bg text-grade-b border-grade-b",
  C: "bg-grade-c-bg text-grade-c border-grade-c",
  D: "bg-grade-d-bg text-grade-d border-grade-d",
  E: "bg-grade-e-bg text-grade-e border-grade-e",
};

export function GradeBadge({ grade, size = "md", capped = false }: { grade: Grade | null | undefined; size?: "sm" | "md" | "lg" | "xl"; capped?: boolean }) {
  const { t } = useTranslation();
  const dimensions = { sm: "size-7 text-small", md: "size-10 text-h3", lg: "size-14 text-h1", xl: "size-24 text-display" }[size];
  if (!grade) {
    return (
      <span className={cn("inline-flex items-center justify-center rounded-md border border-dashed border-border font-semibold text-fg-secondary", dimensions)} title={t("grade.none")}>
        –
      </span>
    );
  }
  return (
    <span
      role="img"
      aria-label={`${t("grade.label", { grade })} – ${t(`grade.${grade}`)}${capped ? ` (${t("grade.capped")})` : ""}`}
      title={capped ? t("grade.capped") : t(`grade.${grade}`)}
      className={cn("inline-flex items-center justify-center rounded-md border-2 font-semibold tabular-nums", dimensions, gradeClass[grade])}
    >
      {grade}
    </span>
  );
}

export function TrendIndicator({ delta, direction, withinNoise = true }: { delta: number | null | undefined; direction?: "up" | "down" | "flat" | null; withinNoise?: boolean }) {
  const { t } = useTranslation();
  if (delta === null || delta === undefined || !direction) {
    return <span className="inline-flex items-center gap-1 text-caption text-fg-secondary">{t("trend.none")}</span>;
  }
  const flat = withinNoise || direction === "flat";
  const Icon = flat ? ArrowRight : direction === "up" ? ArrowUpRight : ArrowDownRight;
  const tone = flat ? "bg-chip text-fg-secondary" : direction === "up" ? "bg-success-bg text-success-text" : "bg-danger-bg text-danger-text";
  return (
    <span className={cn("inline-flex h-6 items-center gap-1 rounded-sm px-1.5 text-caption whitespace-nowrap", tone)}>
      <Icon aria-hidden className="size-3.5" />
      <span className="sr-only">{t(`trend.${flat ? "flat" : direction}`)}</span>
      {formatSigned(delta, 1)}
    </span>
  );
}

export function DimensionTile({ score, reason, onOpen }: { score: DimensionScore; reason?: ReactNode; onOpen?: () => void }) {
  const { t } = useTranslation();
  const content = (
    <>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-overline uppercase text-fg-secondary" title={t(`dimension.${score.dimension}`)}>
            {t(`dimension.${score.dimension}`)}
          </p>
          {score.dimension === "knowledge" ? <p className="mt-0.5 text-caption font-normal text-fg-secondary">{t("dimension.notIso")}</p> : null}
        </div>
        <GradeBadge grade={score.grade} size="md" />
      </div>
      <div className="mt-3 flex items-center gap-2">
        <span className="text-kpi text-fg tabular-nums">{formatNumber(score.score, 0)}</span>
        <TrendIndicator delta={score.trend?.deltaScore} direction={score.trend?.direction} withinNoise={score.trend?.withinNoise} />
      </div>
      <p className="mt-2 line-clamp-2 text-small text-fg-secondary">{reason ?? score.reason}</p>
      {score.benchmarkPercentile !== null && score.benchmarkPercentile !== undefined ? (
        <p className="mt-1 text-caption text-fg-secondary">{formatPercent(score.benchmarkPercentile)}</p>
      ) : null}
    </>
  );
  return onOpen ? (
    <button type="button" onClick={onOpen} className="card w-full p-5 text-left transition-colors hover:bg-surface-subtle">
      {content}
    </button>
  ) : (
    <div className="card p-5">{content}</div>
  );
}

const severityIcon: Record<Severity, typeof Info> = { info: Info, low: Minus, medium: AlertTriangle, high: ShieldAlert, critical: AlertOctagon };
const severityClass: Record<Severity, string> = {
  info: "text-severity-info",
  low: "text-severity-low",
  medium: "text-severity-medium",
  high: "text-severity-high",
  critical: "text-severity-critical",
};

export function SeverityIcon({ severity, withLabel = false }: { severity: Severity; withLabel?: boolean }) {
  const { t } = useTranslation();
  const Icon = severityIcon[severity];
  return (
    <span className={cn("inline-flex items-center gap-1 text-caption font-semibold", severityClass[severity])} title={t(`severity.${severity}`)}>
      <Icon aria-hidden className="size-4" />
      {withLabel ? t(`severity.${severity}`) : <span className="sr-only">{t(`severity.${severity}`)}</span>}
    </span>
  );
}

export function ImpactChip({ impact }: { impact: GradeImpact | null | undefined }) {
  const { t } = useTranslation();
  if (!impact) return null;
  const dimension = impact.dimension === "overall" ? t("dimension.overall") : t(`dimension.${impact.dimension}`);
  return (
    <Badge tone="info" title={t("impact.label")}>
      <Sparkles aria-hidden />
      {t("impact.chip", { dimension, from: impact.fromGrade, to: impact.toGrade })}
    </Badge>
  );
}

export function EffortChip({ effort }: { effort: Effort | null | undefined }) {
  const { t } = useTranslation();
  if (!effort) return null;
  return <Badge title={t(`effort.${effort}`)}>{t("effort.label", { effort })}</Badge>;
}

export function ProvenanceBadge({ provenance, facts = [] }: { provenance: "template" | "llm"; facts?: string[] }) {
  const { t } = useTranslation();
  return provenance === "llm" ? (
    <Badge tone="info">
      <Bot aria-hidden />
      {t("provenance.llm", { facts: facts.join(", ") })}
    </Badge>
  ) : (
    <Badge>
      <FileText aria-hidden />
      {t("provenance.template")}
    </Badge>
  );
}

export function CandidateBadge() {
  const { t } = useTranslation();
  return (
    <Badge tone="warning" title={t("candidateHint")}>
      {t("candidate")}
    </Badge>
  );
}

export function CoverageChip({ importRate, gaps }: { importRate: number | null | undefined; gaps: number }) {
  const { t } = useTranslation();
  return (
    <span className="inline-flex h-6 items-center gap-1.5 rounded-full bg-chip px-2.5 text-caption whitespace-nowrap text-fg" title={t("coverage.label")}>
      <span aria-hidden className={cn("size-1.5 rounded-full", gaps ? "bg-warning" : "bg-success")} />
      {t("coverage.imports", { rate: formatPercent(importRate) })}
      {gaps ? ` · ${t("coverage.gaps", { count: gaps })}` : ""}
    </span>
  );
}
