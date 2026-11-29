/** One-page A4 management summary as PDF (jsPDF, loaded on demand). */
import { jsPDF } from "jspdf";

import { BAND_LABEL, capitalise, COLORS, fileName, formatInt, PRODUCT, SEVERITIES, SEVERITY_COLORS, toneBg, toneColor, type ManagementSummary } from "./model";

const W = 210;
const M = 15;

/** The standard PDF fonts only cover WinAnsi: map the few typographic characters we use, drop the rest. */
const safe = (text: string) =>
  text
    .replace(/→/g, "->")
    .replace(/≥/g, ">=")
    .replace(/[−‑]/g, "-")
    .replace(/[“”]/g, '"')
    .replace(/[‘’]/g, "'")
    .normalize("NFC")
    .replace(/[^\n\x20-\x7e\xa0-\xff\u2013\u2014\u2026\u2022\u20ac]/g, "");

export function renderPdf(s: ManagementSummary): void {
  buildPdf(s).save(fileName(s, "pdf"));
}

export function buildPdf(s: ManagementSummary): jsPDF {
  const doc = new jsPDF({ unit: "mm", format: "a4", compress: true });
  doc.setProperties({ title: `${s.project} – Management summary`, creator: PRODUCT, subject: "Code quality management summary" });

  const text = (value: string, x: number, y: number, size: number, color: string, opts: { bold?: boolean; align?: "left" | "right" | "center"; maxWidth?: number } = {}) => {
    doc.setFont("helvetica", opts.bold ? "bold" : "normal");
    doc.setFontSize(size);
    doc.setTextColor(color);
    doc.text(safe(value), x, y, { align: opts.align ?? "left", maxWidth: opts.maxWidth });
  };
  const fitLine = (value: string, width: number, size: number, bold = false) => {
    doc.setFont("helvetica", bold ? "bold" : "normal");
    doc.setFontSize(size);
    const lines = doc.splitTextToSize(safe(value), width) as string[];
    return lines.length > 1 ? `${(lines[0] ?? "").replace(/\s+\S*$/, "")} …` : (lines[0] ?? "");
  };
  const heading = (value: string, x: number, y: number) => {
    text(value.toUpperCase(), x, y, 8, COLORS.muted, { bold: true });
  };

  // Header band
  doc.setFillColor(COLORS.brand);
  doc.rect(0, 0, W, 30, "F");
  text("MANAGEMENT SUMMARY", M, 10, 8, COLORS.onBrandMuted, { bold: true });
  text(fitLine(s.project, 130, 20, true), M, 20, 20, COLORS.onBrand, { bold: true });
  const sub = [s.repository, `commit ${s.commit.sha.slice(0, 10)}`, s.commit.date, s.commit.commits ? `${formatInt(s.commit.commits)} commits` : null].filter(Boolean).join("  ·  ");
  text(sub, M, 26, 8.5, COLORS.onBrandMuted);
  text(PRODUCT, W - M, 12, 11, COLORS.onBrand, { bold: true, align: "right" });
  text(`Generated ${s.generatedOn}`, W - M, 18, 8, COLORS.onBrandMuted, { align: "right" });

  // Score box
  const color = toneColor(s.tone);
  doc.setFillColor(toneBg(s.tone));
  doc.setDrawColor(color);
  doc.setLineWidth(0.8);
  doc.roundedRect(M, 38, 42, 42, 3, 3, "FD");
  text("OVERALL SCORE", M + 21, 45, 7, COLORS.muted, { bold: true, align: "center" });
  text(String(s.score), M + 21, 61, 34, color, { bold: true, align: "center" });
  text("of 100", M + 21, 67.5, 8.5, COLORS.muted, { align: "center" });
  text(BAND_LABEL[s.tone], M + 21, 75.5, 11, color, { bold: true, align: "center" });

  // Summary text
  const tx = M + 50;
  const tw = W - M - tx;
  heading("Overall assessment", tx, 42);
  doc.setFont("helvetica", "normal");
  doc.setFontSize(10);
  const lines = (doc.splitTextToSize(safe(s.summary), tw) as string[]).slice(0, 6);
  doc.setTextColor(COLORS.ink);
  doc.text(lines, tx, 48, { lineHeightFactor: 1.35 });
  const trend = s.trend ? `${s.trend.delta > 0 ? "+" : ""}${s.trend.delta} points since ${s.trend.since}` : "No history trend available";
  text(`Trend: ${trend}   ·   Confidence ${Math.round(s.confidence * 100)} %`, tx, 79, 8.5, COLORS.muted);

  // KPI tiles
  const kpis: [string, string][] = [
    ["Lines of code", formatInt(s.codeLines)],
    ["Findings", formatInt(s.findings.total)],
    ["Critical + high", formatInt(s.findings.bySeverity.critical + s.findings.bySeverity.high)],
    ["Drift score", s.drift === null ? "–" : `${Math.round(s.drift)} %`],
  ];
  const kw = (W - 2 * M - 3 * 4) / 4;
  kpis.forEach(([label, value], i) => {
    const x = M + i * (kw + 4);
    doc.setFillColor(COLORS.subtle);
    doc.setDrawColor(COLORS.line);
    doc.setLineWidth(0.3);
    doc.roundedRect(x, 88, kw, 20, 2, 2, "FD");
    text(label.toUpperCase(), x + 4, 94, 7, COLORS.muted, { bold: true });
    text(value, x + 4, 103.5, 15, COLORS.ink, { bold: true });
  });
  const facts = [
    s.languages.length ? `Main languages: ${s.languages.map(capitalise).join(", ")}` : null,
    s.complexity === null ? null : `Mean cognitive complexity ${s.complexity.toFixed(1)} per function`,
  ].filter(Boolean).join("   ·   ");
  text(facts, M, 113, 7.5, COLORS.muted, { maxWidth: W - 2 * M });

  // Areas (left column)
  heading("Quality by area (1–100)", M, 122);
  const barX = M + 38;
  const barW = 42;
  s.areas.forEach((a, i) => {
    const y = 129 + i * 7;
    text(fitLine(a.name, 36, 9), M, y + 2.6, 9, COLORS.ink);
    doc.setFillColor(COLORS.line);
    doc.roundedRect(barX, y, barW, 3.6, 1.2, 1.2, "F");
    if (a.score !== null) {
      doc.setFillColor(toneColor(a.tone));
      doc.roundedRect(barX, y, Math.max(2.4, (barW * a.score) / 100), 3.6, 1.2, 1.2, "F");
    }
    text(a.score === null ? "n/a" : String(a.score), barX + barW + 9, y + 2.9, 9, a.score === null ? COLORS.muted : toneColor(a.tone), { bold: true, align: "right" });
  });

  // Findings by severity + trend (right column)
  const rx = 112;
  const rw = W - M - rx;
  heading("Findings by severity", rx, 122);
  const total = SEVERITIES.reduce((n, sev) => n + s.findings.bySeverity[sev], 0);
  let cx = rx;
  doc.setFillColor(COLORS.line);
  doc.roundedRect(rx, 126, rw, 5, 1.2, 1.2, "F");
  for (const sev of SEVERITIES) {
    const w = total ? (rw * s.findings.bySeverity[sev]) / total : 0;
    if (w > 0) {
      doc.setFillColor(SEVERITY_COLORS[sev]);
      doc.rect(cx, 126, w, 5, "F");
      cx += w;
    }
  }
  SEVERITIES.forEach((sev, i) => {
    const x = rx + (i % 3) * (rw / 3);
    const y = 137 + Math.floor(i / 3) * 5;
    doc.setFillColor(SEVERITY_COLORS[sev]);
    doc.circle(x + 1.2, y - 1.1, 1.2, "F");
    text(`${capitalise(sev)} ${formatInt(s.findings.bySeverity[sev])}`, x + 3.8, y, 8, COLORS.ink);
  });

  heading("Overall score over time", rx, 152);
  const chart = { x: rx, y: 155, w: rw, h: 18 };
  doc.setDrawColor(COLORS.line);
  doc.setLineWidth(0.2);
  for (const v of [0, 50, 100]) {
    const y = chart.y + chart.h - (chart.h * v) / 100;
    doc.line(chart.x, y, chart.x + chart.w, y);
  }
  if (s.history.length > 1) {
    const pts = s.history.map((p, i) => [chart.x + (chart.w * i) / (s.history.length - 1), chart.y + chart.h - (chart.h * p.value) / 100] as const);
    doc.setDrawColor(COLORS.brand);
    doc.setLineWidth(0.7);
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1];
      const b = pts[i];
      if (a && b) doc.line(a[0], a[1], b[0], b[1]);
    }
    const end = pts[pts.length - 1];
    if (end) {
      doc.setFillColor(COLORS.brand);
      doc.circle(end[0], end[1], 1, "F");
    }
    text(s.history[0]?.date.slice(0, 7) ?? "", chart.x, chart.y + chart.h + 3.5, 7, COLORS.muted);
    text(s.history[s.history.length - 1]?.date.slice(0, 7) ?? "", chart.x + chart.w, chart.y + chart.h + 3.5, 7, COLORS.muted, { align: "right" });
  } else {
    text("Not enough history for a trend", chart.x + chart.w / 2, chart.y + chart.h / 2 + 1, 8, COLORS.muted, { align: "center" });
  }

  // Top priorities
  heading("What to fix first", M, 189);
  if (!s.priorities.length) text("No prioritised findings – nothing urgent to fix.", M, 196, 9.5, COLORS.ink);
  s.priorities.forEach((p, i) => {
    const y = 194 + i * 13;
    doc.setFillColor(COLORS.brand);
    doc.circle(M + 3, y + 2.4, 3, "F");
    text(String(i + 1), M + 3, y + 3.6, 9, COLORS.onBrand, { bold: true, align: "center" });
    text(fitLine(p.title, W - 2 * M - 40, 10, true), M + 9, y + 3.2, 10, COLORS.ink, { bold: true });
    const meta = [p.area, capitalise(p.severity), p.effort].filter(Boolean).join("  ·  ");
    text(meta, M + 9, y + 8.2, 8, COLORS.muted);
    if (p.impact) {
      text(`Overall ${p.impact}`, W - M, y + 3.2, 9, COLORS.brand, { bold: true, align: "right" });
      text("expected score impact", W - M, y + 8.2, 7, COLORS.muted, { align: "right" });
    }
  });

  // Footer
  doc.setDrawColor(COLORS.line);
  doc.setLineWidth(0.3);
  doc.line(M, 281, W - M, 281);
  text(
    `${PRODUCT} · deterministic static analysis, no repository code executed · scores 1–100 (≥ 70 good, ≥ 50 fair, below poor) · drift = share of quality metrics worse than their baseline`,
    M,
    286,
    7,
    COLORS.muted,
    { maxWidth: W - 2 * M },
  );

  return doc;
}
