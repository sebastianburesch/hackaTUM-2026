/**
 * Management summary: the few numbers a manager needs, built from data the dashboard already loads
 * (overview view, ranked findings, findings index). Pure – the PDF and PowerPoint renderers only lay it out.
 */
import theme from "@reposcope/design-tokens/pptx-theme.json";

import type { FindingOut, OverviewView, Severity } from "../../../lib/api";

export const PRODUCT = "RepoMonitor";
export const SEVERITIES: Severity[] = ["critical", "high", "medium", "low", "info"];

/** Documents are always light: colours come from the light design-token theme, as for the server-side exports. */
const C = theme.colors as Record<string, string>;
const c = (name: string) => C[name] ?? C.text ?? "";

export const COLORS = {
  brand: c("brand-700"),
  onBrand: c("surface"),
  onBrandMuted: c("nav-fg"),
  ink: c("text"),
  muted: c("text-secondary"),
  line: c("border"),
  subtle: c("surface-subtle"),
  good: c("grade-a"),
  goodBg: c("grade-a-bg"),
  fair: c("grade-c"),
  fairBg: c("grade-c-bg"),
  poor: c("grade-e"),
  poorBg: c("grade-e-bg"),
  none: c("chart-prev"),
} as const;

export const SEVERITY_COLORS: Record<Severity, string> = {
  critical: c("severity-critical"),
  high: c("severity-high"),
  medium: c("severity-medium"),
  low: c("severity-low"),
  info: c("severity-info"),
};

export type Tone = "good" | "fair" | "poor" | "none";

export interface SummaryArea {
  name: string;
  score: number | null;
  tone: Tone;
}

export interface SummaryPriority {
  title: string;
  area: string;
  severity: Severity;
  effort: string | null;
  /** Expected change of the overall score if fixed (simulation), e.g. "+6.0"; null without one. */
  impact: string | null;
}

export interface ManagementSummary {
  project: string;
  repository: string | null;
  generatedOn: string;
  commit: { sha: string; date: string; branch: string | null; commits: number | null };
  score: number;
  tone: Tone;
  /** Latest drift score in percent (share of tracked metrics worse than their baseline band). */
  drift: number | null;
  /** Latest mean cognitive complexity per function. */
  complexity: number | null;
  confidence: number;
  verdict: string;
  summary: string;
  trend: { delta: number; since: string } | null;
  codeLines: number | null;
  languages: string[];
  areas: SummaryArea[];
  findings: { total: number; bySeverity: Record<Severity, number> };
  priorities: SummaryPriority[];
  history: { date: string; value: number }[];
}

export interface SummaryInput {
  overview: OverviewView;
  findings: FindingOut[];
  ranks: number[];
  total: number;
  severityCounts: Partial<Record<string, number>> | null;
  project: string;
  repository: string | null;
  areaName: (dimension: string) => string;
  today?: Date;
}

export const toneOf = (score: number | null | undefined): Tone =>
  score === null || score === undefined ? "none" : score >= 70 ? "good" : score >= 50 ? "fair" : "poor";

export const toneColor = (tone: Tone) => ({ good: COLORS.good, fair: COLORS.fair, poor: COLORS.poor, none: COLORS.none })[tone];
export const toneBg = (tone: Tone) => ({ good: COLORS.goodBg, fair: COLORS.fairBg, poor: COLORS.poorBg, none: COLORS.subtle })[tone];

/** Band label shown next to scores (same bands as the dashboard). */
export const BAND_LABEL: Record<Tone, string> = { good: "Good", fair: "Fair", poor: "Poor", none: "Not rated" };

const latest = (points: { value?: number | null }[] | undefined) => {
  const values = (points ?? []).map((p) => p.value).filter((v): v is number => v !== null && v !== undefined);
  const last = values[values.length - 1];
  return last === undefined ? null : Math.round(last * 10) / 10;
};

const round = (v: number | null | undefined) => (v === null || v === undefined ? null : Math.max(1, Math.min(100, Math.round(v))));
const EFFORT: Record<string, string> = { S: "small effort", M: "medium effort", L: "large effort" };

export function buildSummary(input: SummaryInput): ManagementSummary {
  const { overview } = input;
  const history = (overview.history?.overall ?? []).flatMap((p) => (p.value === null || p.value === undefined ? [] : [{ date: p.date, value: p.value }]));
  const first = history[0];
  const last = history[history.length - 1];
  const bySeverity = Object.fromEntries(SEVERITIES.map((s) => [s, 0])) as Record<Severity, number>;
  if (input.severityCounts) {
    for (const s of SEVERITIES) bySeverity[s] = input.severityCounts[s] ?? 0;
  } else {
    for (const f of input.findings) bySeverity[f.severity] += 1;
  }
  const ranked = input.findings
    .map((f, i) => ({ f, rank: input.ranks[i] ?? Number.POSITIVE_INFINITY }))
    .filter(({ f }) => !f.isCandidate)
    .sort((a, b) => a.rank - b.rank)
    .slice(0, 5);
  const lines = overview.coverage.languages.reduce<number | null>((sum, l) => (l.codeLines === null || l.codeLines === undefined ? sum : (sum ?? 0) + l.codeLines), null);
  const languages = [...overview.coverage.languages].sort((a, b) => (b.codeLines ?? 0) - (a.codeLines ?? 0)).slice(0, 3).map((l) => l.language);

  return {
    project: input.project,
    repository: input.repository,
    generatedOn: (input.today ?? new Date()).toISOString().slice(0, 10),
    commit: { sha: overview.lastCommit.sha, date: overview.lastCommit.date.slice(0, 10), branch: overview.lastCommit.ref ?? null, commits: overview.lastCommit.commitCount ?? null },
    score: round(overview.overall.score) ?? 1,
    tone: toneOf(overview.overall.score),
    drift: latest(overview.history?.driftScore),
    complexity: latest(overview.history?.cognitiveComplexity),
    confidence: overview.overall.confidence,
    verdict: overview.overall.verdict,
    summary: overview.summary.text,
    trend: first && last && history.length > 1 ? { delta: Math.round(last.value - first.value), since: first.date.slice(0, 10) } : null,
    codeLines: lines,
    languages,
    areas: overview.dimensions.map((d) => ({ name: input.areaName(d.dimension), score: round(d.score), tone: toneOf(d.score) })),
    findings: { total: input.total, bySeverity },
    priorities: ranked.map(({ f }) => {
      const impact = f.impact.find((i) => i.dimension === "overall");
      const delta = impact ? Math.round((impact.toScore - impact.fromScore) * 10) / 10 : 0;
      return {
        title: f.title,
        area: input.areaName(f.dimension),
        severity: f.severity,
        effort: f.effort ? (EFFORT[f.effort] ?? f.effort) : null,
        impact: delta > 0 ? `+${delta.toFixed(1)}` : null,
      };
    }),
    history,
  };
}

export const formatInt = (v: number | null) => (v === null ? "–" : new Intl.NumberFormat("en-GB").format(v));
export const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function fileName(summary: ManagementSummary, ext: "pdf" | "pptx"): string {
  const slug = `${summary.project}`.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "analysis";
  return `${slug}-management-summary-${summary.generatedOn}.${ext}`;
}
