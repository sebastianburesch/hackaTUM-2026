/** Management summary model: numbers come straight from the overview and the ranked findings. */
import findings from "../../../mocks/fixtures/findings.json";
import overview from "../../../mocks/fixtures/overview.json";
import type { FindingPage, OverviewView } from "../../../lib/api";
import { buildSummary, fileName } from "./model";

const page = findings as unknown as FindingPage;

describe("management summary model", () => {
  const summary = buildSummary({
    overview: overview as unknown as OverviewView,
    findings: page.items,
    ranks: page.ranks,
    total: page.total,
    severityCounts: null,
    project: "Layered Shop",
    repository: "github.com/o/r",
    areaName: (d) => d,
    today: new Date("2026-11-29T10:00:00Z"),
  });

  it("takes score, band and areas from the overview – no grades", () => {
    expect(summary.score).toBe(58);
    expect(summary.tone).toBe("fair");
    expect(JSON.stringify(summary)).not.toMatch(/Grade|→/);
    expect(summary.priorities.every((p) => p.impact === null || /^\+\d+\.\d$/.test(p.impact))).toBe(true);
    expect(summary.areas.map((a) => a.score)).toEqual([29, 89, 100, 3, null, 40]);
    expect(summary.codeLines).toBe(290);
  });

  it("lists at most five priorities in rank order and counts severities", () => {
    expect(summary.priorities.length).toBeLessThanOrEqual(5);
    expect(summary.priorities[0]?.title).toBe(page.items[page.ranks.indexOf(1)]?.title);
    const counted = Object.values(summary.findings.bySeverity).reduce((a, b) => a + b, 0);
    expect(counted).toBe(page.items.length);
  });

  it("names the file after project and date", () => {
    expect(fileName(summary, "pdf")).toBe("layered-shop-management-summary-2026-11-29.pdf");
  });
});
