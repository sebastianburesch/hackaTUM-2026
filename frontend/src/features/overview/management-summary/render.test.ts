/**
 * Smoke test of both renderers on the recorded fixtures: the PDF is exactly one page, the deck three slides.
 * Set MANAGEMENT_SUMMARY_OUT=<dir> to write the files for a visual check.
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import findings from "../../../mocks/fixtures/findings.json";
import overview from "../../../mocks/fixtures/overview.json";
import type { FindingPage, OverviewView } from "../../../lib/api";
import { buildSummary, fileName } from "./model";
import { buildPdf } from "./pdf";
import { buildPptx } from "./pptx";

const page = findings as unknown as FindingPage;
const summary = buildSummary({
  overview: overview as unknown as OverviewView,
  findings: page.items,
  ranks: page.ranks,
  total: page.total,
  severityCounts: null,
  project: "Layered Shop",
  repository: "github.com/reposcope-fixtures/layered-java",
  areaName: (d) => ({ knowledge: "Knowledge distribution" })[d] ?? d.charAt(0).toUpperCase() + d.slice(1),
  today: new Date("2026-11-29T10:00:00Z"),
});
const out = process.env.MANAGEMENT_SUMMARY_OUT;

describe("management summary renderers", () => {
  it("renders a one-page PDF", () => {
    const doc = buildPdf(summary);
    expect(doc.getNumberOfPages()).toBe(1);
    const bytes = doc.output("arraybuffer");
    expect(bytes.byteLength).toBeGreaterThan(2000);
    if (out) {
      mkdirSync(out, { recursive: true });
      writeFileSync(join(out, fileName(summary, "pdf")), Buffer.from(bytes));
    }
  });

  it("renders a three-slide deck", async () => {
    const deck = buildPptx(summary);
    const data = (await deck.write({ outputType: "nodebuffer" })) as Buffer;
    expect(data.byteLength).toBeGreaterThan(10_000);
    expect(data.toString("latin1").match(/ppt\/slides\/slide\d+\.xml/g)?.length).toBeGreaterThanOrEqual(3);
    if (out) writeFileSync(join(out, fileName(summary, "pptx")), data);
  }, 20_000);
});
