/** Three-slide management summary as PowerPoint (pptxgenjs, loaded on demand) with native, editable charts. */
import PptxGenJS from "pptxgenjs";

import { BAND_LABEL, capitalise, COLORS, fileName, formatInt, PRODUCT, SEVERITIES, SEVERITY_COLORS, toneBg, toneColor, type ManagementSummary } from "./model";

const FONT = "Calibri";
const hex = (c: string) => c.replace("#", "").toUpperCase();
const W = 13.333;
const M = 0.6;

type Slide = ReturnType<PptxGenJS["addSlide"]>;

export async function renderPptx(s: ManagementSummary): Promise<void> {
  await buildPptx(s).writeFile({ fileName: fileName(s, "pptx"), compression: true });
}

export function buildPptx(s: ManagementSummary): PptxGenJS {
  const pptx = new PptxGenJS();
  pptx.layout = "LAYOUT_WIDE";
  pptx.author = PRODUCT;
  pptx.company = PRODUCT;
  pptx.title = `${s.project} – Management summary`;

  const header = (slide: Slide, title: string, page: number) => {
    slide.background = { color: hex(COLORS.onBrand) };
    slide.addShape(pptx.ShapeType.rect, { x: 0, y: 0, w: W, h: 0.95, fill: { color: hex(COLORS.brand) }, line: { color: hex(COLORS.brand) } });
    slide.addText("MANAGEMENT SUMMARY", { x: M, y: 0.12, w: 6, h: 0.3, fontFace: FONT, fontSize: 10, bold: true, color: hex(COLORS.onBrandMuted), margin: 0 });
    slide.addText(title, { x: M, y: 0.4, w: 9.5, h: 0.45, fontFace: FONT, fontSize: 22, bold: true, color: hex(COLORS.onBrand), margin: 0, fit: "shrink" });
    slide.addText(PRODUCT, { x: W - M - 3, y: 0.2, w: 3, h: 0.35, fontFace: FONT, fontSize: 14, bold: true, color: hex(COLORS.onBrand), align: "right", margin: 0 });
    slide.addText(`${s.project} · ${s.commit.date}`, { x: W - M - 4, y: 0.52, w: 4, h: 0.3, fontFace: FONT, fontSize: 10, color: hex(COLORS.onBrandMuted), align: "right", margin: 0 });
    slide.addText(
      [
        { text: `${PRODUCT} · deterministic static analysis · commit ${s.commit.sha.slice(0, 10)} · generated ${s.generatedOn}`, options: {} },
        { text: `   ${page} / 3`, options: { bold: true } },
      ],
      { x: M, y: 7.05, w: W - 2 * M, h: 0.3, fontFace: FONT, fontSize: 9, color: hex(COLORS.muted), margin: 0 },
    );
  };
  const label = (slide: Slide, value: string, x: number, y: number, w = 6) =>
    slide.addText(value.toUpperCase(), { x, y, w, h: 0.3, fontFace: FONT, fontSize: 11, bold: true, color: hex(COLORS.muted), margin: 0, charSpacing: 1 });

  // 1 · Verdict and key figures
  const one = pptx.addSlide();
  header(one, s.project, 1);
  const color = hex(toneColor(s.tone));
  one.addShape(pptx.ShapeType.roundRect, { x: M, y: 1.35, w: 2.6, h: 2.6, rectRadius: 0.12, fill: { color: hex(toneBg(s.tone)) }, line: { color, width: 2.5 } });
  one.addText("OVERALL SCORE", { x: M, y: 1.5, w: 2.6, h: 0.3, fontFace: FONT, fontSize: 10, bold: true, color: hex(COLORS.muted), align: "center", margin: 0 });
  one.addText(String(s.score), { x: M, y: 1.75, w: 2.6, h: 1.3, fontFace: FONT, fontSize: 72, bold: true, color, align: "center", margin: 0 });
  one.addText("of 100", { x: M, y: 2.95, w: 2.6, h: 0.35, fontFace: FONT, fontSize: 13, color: hex(COLORS.muted), align: "center", margin: 0 });
  one.addText(BAND_LABEL[s.tone], { x: M, y: 3.3, w: 2.6, h: 0.5, fontFace: FONT, fontSize: 22, bold: true, color, align: "center", margin: 0 });

  label(one, "Overall assessment", 3.7, 1.35);
  one.addText(s.summary, { x: 3.7, y: 1.7, w: W - M - 3.7, h: 1.75, fontFace: FONT, fontSize: 17, color: hex(COLORS.ink), valign: "top", margin: 0, fit: "shrink", paraSpaceAfter: 4 });
  const trend = s.trend ? `${s.trend.delta > 0 ? "+" : ""}${s.trend.delta} points since ${s.trend.since}` : "no history trend available";
  one.addText(`Trend: ${trend}   ·   Confidence ${Math.round(s.confidence * 100)} %${s.languages.length ? `   ·   ${s.languages.map(capitalise).join(", ")}` : ""}`, {
    x: 3.7,
    y: 3.55,
    w: W - M - 3.7,
    h: 0.35,
    fontFace: FONT,
    fontSize: 12,
    color: hex(COLORS.muted),
    margin: 0,
  });

  const kpis: [string, string][] = [
    ["Lines of code", formatInt(s.codeLines)],
    ["Findings", formatInt(s.findings.total)],
    ["Critical + high", formatInt(s.findings.bySeverity.critical + s.findings.bySeverity.high)],
    ["Drift score", s.drift === null ? "–" : `${Math.round(s.drift)} %`],
  ];
  one.addText(
    [
      s.commit.commits ? `${formatInt(s.commit.commits)} commits analysed` : null,
      s.complexity === null ? null : `mean cognitive complexity ${s.complexity.toFixed(1)} per function`,
      "drift score = share of tracked quality metrics worse than their baseline band",
    ]
      .filter(Boolean)
      .join("   ·   "),
    { x: M, y: 6.3, w: W - 2 * M, h: 0.3, fontFace: FONT, fontSize: 11, color: hex(COLORS.muted), margin: 0 },
  );
  const kw = (W - 2 * M - 3 * 0.3) / 4;
  kpis.forEach(([name, value], i) => {
    const x = M + i * (kw + 0.3);
    one.addShape(pptx.ShapeType.roundRect, { x, y: 4.55, w: kw, h: 1.55, rectRadius: 0.08, fill: { color: hex(COLORS.subtle) }, line: { color: hex(COLORS.line), width: 1 } });
    one.addText(name.toUpperCase(), { x: x + 0.25, y: 4.75, w: kw - 0.5, h: 0.3, fontFace: FONT, fontSize: 11, bold: true, color: hex(COLORS.muted), margin: 0 });
    one.addText(value, { x: x + 0.25, y: 5.15, w: kw - 0.5, h: 0.7, fontFace: FONT, fontSize: 36, bold: true, color: hex(COLORS.ink), margin: 0 });
  });

  // 2 · Areas, severities, trend
  const two = pptx.addSlide();
  header(two, "Quality by area", 2);
  label(two, "Score per area (1–100)", M, 1.25);
  const barX = M + 2.9;
  const barW = 4.2;
  s.areas.forEach((a, i) => {
    const y = 1.75 + i * 0.78;
    two.addText(a.name, { x: M, y, w: 2.8, h: 0.4, fontFace: FONT, fontSize: 15, color: hex(COLORS.ink), margin: 0, valign: "middle" });
    two.addShape(pptx.ShapeType.roundRect, { x: barX, y: y + 0.1, w: barW, h: 0.22, rectRadius: 0.05, fill: { color: hex(COLORS.line) }, line: { color: hex(COLORS.line) } });
    if (a.score !== null) {
      const c = hex(toneColor(a.tone));
      two.addShape(pptx.ShapeType.roundRect, { x: barX, y: y + 0.1, w: Math.max(0.12, (barW * a.score) / 100), h: 0.22, rectRadius: 0.05, fill: { color: c }, line: { color: c } });
    }
    two.addText(a.score === null ? "n/a" : String(a.score), { x: barX + barW + 0.1, y, w: 0.8, h: 0.4, fontFace: FONT, fontSize: 17, bold: true, color: a.score === null ? hex(COLORS.muted) : hex(toneColor(a.tone)), align: "right", margin: 0, valign: "middle" });
  });
  two.addText("Bands: ≥ 70 good · ≥ 50 fair · below 50 poor", { x: M, y: 6.5, w: 7, h: 0.3, fontFace: FONT, fontSize: 10, color: hex(COLORS.muted), margin: 0 });

  const rx = 8.4;
  const rw = W - M - rx;
  label(two, `Findings by severity (${formatInt(s.findings.total)})`, rx, 1.25, rw);
  const present = SEVERITIES.filter((sev) => s.findings.bySeverity[sev] > 0);
  if (present.length) {
    two.addChart(pptx.ChartType.doughnut, [{ name: "Findings", labels: present.map(capitalise), values: present.map((sev) => s.findings.bySeverity[sev]) }], {
      x: rx,
      y: 1.55,
      w: rw,
      h: 2.45,
      holeSize: 58,
      chartColors: present.map((sev) => hex(SEVERITY_COLORS[sev])),
      showLegend: true,
      legendPos: "r",
      legendFontSize: 11,
      legendFontFace: FONT,
      showValue: true,
      showPercent: false,
      dataLabelColor: hex(COLORS.onBrand),
      dataLabelFontSize: 10,
    });
  } else {
    two.addText("No findings", { x: rx, y: 2.4, w: rw, h: 0.5, fontFace: FONT, fontSize: 14, color: hex(COLORS.muted), align: "center" });
  }
  label(two, "Overall score over time", rx, 4.2, rw);
  if (s.history.length > 1) {
    two.addChart(pptx.ChartType.line, [{ name: "Overall score", labels: s.history.map((p) => p.date.slice(0, 7)), values: s.history.map((p) => Math.round(p.value)) }], {
      x: rx,
      y: 4.5,
      w: rw,
      h: 2.2,
      chartColors: [hex(COLORS.brand)],
      lineSize: 2,
      lineDataSymbol: "none",
      valAxisMinVal: 0,
      valAxisMaxVal: 100,
      valAxisMajorUnit: 50,
      valAxisLabelFontSize: 9,
      catAxisLabelFontSize: 9,
      catAxisLabelFrequency: String(Math.max(1, Math.ceil(s.history.length / 6))),
      valGridLine: { color: hex(COLORS.line), size: 0.5 },
      catGridLine: { style: "none" },
      showLegend: false,
    });
  } else {
    two.addText("Not enough history for a trend", { x: rx, y: 5.2, w: rw, h: 0.5, fontFace: FONT, fontSize: 13, color: hex(COLORS.muted), align: "center" });
  }

  // 3 · What to fix first
  const three = pptx.addSlide();
  header(three, "What to fix first", 3);
  if (!s.priorities.length) {
    three.addText("No prioritised findings – nothing urgent to fix.", { x: M, y: 1.5, w: W - 2 * M, h: 0.6, fontFace: FONT, fontSize: 18, color: hex(COLORS.ink) });
  }
  s.priorities.forEach((p, i) => {
    const y = 1.3 + i * 1.08;
    three.addShape(pptx.ShapeType.roundRect, { x: M, y, w: W - 2 * M, h: 0.9, rectRadius: 0.06, fill: { color: i % 2 ? hex(COLORS.onBrand) : hex(COLORS.subtle) }, line: { color: hex(COLORS.line), width: 1 } });
    three.addShape(pptx.ShapeType.ellipse, { x: M + 0.2, y: y + 0.2, w: 0.5, h: 0.5, fill: { color: hex(COLORS.brand) }, line: { color: hex(COLORS.brand) } });
    three.addText(String(i + 1), { x: M + 0.2, y: y + 0.2, w: 0.5, h: 0.5, fontFace: FONT, fontSize: 16, bold: true, color: hex(COLORS.onBrand), align: "center", valign: "middle", margin: 0 });
    three.addText(p.title, { x: M + 0.95, y: y + 0.1, w: 8.9, h: 0.42, fontFace: FONT, fontSize: 16, bold: true, color: hex(COLORS.ink), margin: 0, fit: "shrink" });
    three.addText(
      [
        { text: capitalise(p.severity), options: { bold: true, color: hex(SEVERITY_COLORS[p.severity]) } },
        { text: `  ·  ${p.area}${p.effort ? `  ·  ${p.effort}` : ""}`, options: { color: hex(COLORS.muted) } },
      ],
      { x: M + 0.95, y: y + 0.5, w: 8.9, h: 0.32, fontFace: FONT, fontSize: 12, margin: 0 },
    );
    if (p.impact) {
      three.addText([{ text: "Expected score impact\n", options: { fontSize: 10, color: hex(COLORS.muted) } }, { text: `Overall ${p.impact}`, options: { fontSize: 16, bold: true, color: hex(COLORS.brand) } }], {
        x: W - M - 2.6,
        y: y + 0.1,
        w: 2.4,
        h: 0.72,
        fontFace: FONT,
        align: "right",
        valign: "middle",
        margin: 0,
      });
    }
  });

  return pptx;
}
