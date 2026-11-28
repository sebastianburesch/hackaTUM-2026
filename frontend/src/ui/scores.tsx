/**
 * Score, trend, severity, impact, effort, provenance, candidate and coverage indicators.
 * Never colour alone: grades always show the letter, severities an icon and text (Abschnitt 28.8).
 */
import { AlertOctagon, AlertTriangle, ArrowDownRight, ArrowRight, ArrowUpRight, Bot, FileText, Info, Minus, ShieldAlert, Sparkles } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { Effort, GradeImpact, Severity } from "../lib/api";
import { cn } from "../lib/cn";
import { formatPercent, formatSigned } from "../lib/format";
import { Badge } from "./primitives";

/** Score on the 1–100 scale as shown everywhere (rounded, never below 1). */
export function displayScore(score: number | null | undefined): number | null {
  if (score === null || score === undefined) return null;
  return Math.max(1, Math.min(100, Math.round(score)));
}

/** Colour band of a score: good ≥ 70, fair ≥ 50, poor below (same bands as the exports). */
export function scoreTone(score: number | null | undefined): "good" | "fair" | "poor" | "none" {
  if (score === null || score === undefined) return "none";
  return score >= 70 ? "good" : score >= 50 ? "fair" : "poor";
}

const toneClass = {
  good: "bg-grade-a-bg text-grade-a border-grade-a",
  fair: "bg-grade-c-bg text-grade-c border-grade-c",
  poor: "bg-grade-e-bg text-grade-e border-grade-e",
  none: "border-dashed border-border text-fg-secondary",
} as const;

export function ScoreBadge({ score, size = "md" }: { score: number | null | undefined; size?: "sm" | "md" | "lg" | "xl" }) {
  const value = displayScore(score);
  const dimensions = { sm: "h-7 min-w-9 text-small", md: "h-10 min-w-12 text-h3", lg: "h-14 min-w-16 text-h2", xl: "h-24 min-w-28 text-display" }[size];
  return (
    <span
      role="img"
      aria-label={value === null ? "No score" : `Score ${value} of 100`}
      className={cn("inline-flex items-center justify-center rounded-md border-2 px-2 font-semibold tabular-nums", dimensions, toneClass[scoreTone(score)])}
    >
      {value ?? "–"}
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
  const delta = impact.toScore - impact.fromScore;
  return (
    <Badge tone="info" title={t("impact.label")}>
      <Sparkles aria-hidden />
      {dimension} {formatSigned(delta, 1)}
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
