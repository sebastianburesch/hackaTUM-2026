/**
 * Formatters (Abschnitt 17.1): numbers, percent, dates, durations, "Top x %". German locale by default,
 * typographic minus, tabular digits come from the CSS (`font-variant-numeric`). `null` renders as "–"
 * (Abschnitt 2.5: null is not 0).
 */
import i18n from "./i18n";

const MINUS = "−";
const NULL = "–";
const cache = new Map<string, Intl.NumberFormat>();

function locale(): string {
  return i18n.language === "en" ? "en-GB" : "de-DE";
}

function nf(options: Intl.NumberFormatOptions): Intl.NumberFormat {
  const key = `${locale()}|${JSON.stringify(options)}`;
  let formatter = cache.get(key);
  if (!formatter) {
    formatter = new Intl.NumberFormat(locale(), options);
    cache.set(key, formatter);
  }
  return formatter;
}

const minus = (text: string) => text.replace(/^-/, MINUS);

export function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined) return NULL;
  return minus(nf({ minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value));
}

export function formatPercent(ratio: number | null | undefined, digits = 0): string {
  if (ratio === null || ratio === undefined) return NULL;
  return minus(nf({ style: "percent", minimumFractionDigits: digits, maximumFractionDigits: digits }).format(ratio));
}

export function formatSigned(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined) return NULL;
  const sign = value > 0 ? "+" : value < 0 ? MINUS : "±";
  return `${sign}${formatNumber(Math.abs(value), digits)}`;
}

/** "Top 1 %" for a percentile rank in (0, 1] (higher = more extreme). */
export function formatTopPercent(percentile: number | null | undefined): string {
  if (percentile === null || percentile === undefined) return NULL;
  const top = Math.max(1, Math.round((1 - percentile) * 100));
  return i18n.t("common:format.top", { value: top });
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return NULL;
  return new Intl.DateTimeFormat(locale(), { dateStyle: "medium" }).format(new Date(value));
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return NULL;
  return new Intl.DateTimeFormat(locale(), { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return NULL;
  if (ms < 1000) return `${ms} ms`;
  const seconds = ms / 1000;
  if (seconds < 60) return `${formatNumber(seconds, 1)} s`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes} min ${Math.round(seconds % 60)} s`;
}

export function shortSha(sha: string | null | undefined): string {
  return sha ? sha.slice(0, 8) : NULL;
}
