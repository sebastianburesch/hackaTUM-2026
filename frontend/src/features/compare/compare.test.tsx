/** FE-10 acceptance: preset → comparison job → verdict banner, waterfall, findings tabs, AI-era "Indiz". */
import { fireEvent, render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";
import { waterfallBars } from "./types";

class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
beforeAll(() => {
  globalThis.ResizeObserver ??= NoopResizeObserver as unknown as typeof ResizeObserver;
  server.listen({ onUnhandledRequest: "error" });
});
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const side = (grade: string, score: number) => ({ analysisId: "x", commitSha: "a".repeat(40), commitDate: "2025-01-01T00:00:00Z", grade, score });
const comparison = {
  base: side("C", 51),
  head: side("D", 44),
  preset: "ai-march-2025",
  verdict: { kind: "worsened", significant: true, reasoning: "Modularität verliert am meisten.", reasoningProvenance: "template" },
  waterfall: { baseRating: 3.05, headRating: 2.75, items: [{ dimension: "modularity", weight: 0.3, deltaRating: -1, contribution: -0.3 }] },
  dimensionDeltas: [{ metricId: "modularity", entityId: "repo:", base: 34, head: 28, delta: -6, withinNoise: false }],
  metricDeltas: [],
  findings: [{ fingerprint: "c9514daed081a9bc", ruleId: "ARCH-001", status: "new", title: "Neuer Zyklus", facts: ["hinzugekommene Module: order"] }],
  architecture: { addedEdges: ["module:order→module:payment"], removedEdges: [], changedEdges: [], newCycles: ["order⇄payment"], resolvedCycles: [], newViolations: [], resolvedViolations: [], propagationCostDelta: 0.04, edgeSetJaccardDistance: 0.2, driftClass: "erosion" },
  era: { windowBefore: ["2024-03-01T00:00:00Z", "2025-03-01T00:00:00Z"], windowAfter: ["2025-03-01T00:00:00Z", "2025-05-05T00:00:00Z"], signals: [{ id: "rework", label: "Rework", before: 0.1, after: 0.2, direction: "worse", evidence: "mehr Umschreiben", isIndication: true }] },
  moduleTable: [],
  compareUrl: "https://github.com/x/y/compare/a...b",
};

describe("FE-10 compare", () => {
  it("runs a preset comparison and shows the verdict", async () => {
    server.use(
      http.get("/api/v1/projects/:pid/compare-presets", () => HttpResponse.json([{ id: "ai-march-2025", label: "Vor/nach KI (März 2025)", baseSha: null, headSha: null, available: true }])),
      http.post("/api/v1/projects/:pid/comparisons", () => HttpResponse.json({ comparisonId: "cmp-1", jobIds: ["j"] }, { status: 202 })),
      http.get("/api/v1/comparisons/:cid", () =>
        HttpResponse.json({ id: "cmp-1", projectId: "demo-project", baseAnalysisId: "x", headAnalysisId: "y", preset: "ai-march-2025", status: "succeeded", verdict: "worsened", data: comparison, createdAt: "2026-01-01T00:00:00Z", finishedAt: null }),
      ),
    );
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-project/compare"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Vor/nach KI (März 2025)" }));
    expect(await screen.findByText("Schlechter geworden")).toBeInTheDocument();
    expect(router.state.location.search).toContain("cid=cmp-1");
    expect(screen.getByText("Drift-Klasse: Erosion")).toBeInTheDocument();
    expect(screen.getByText("Neuer Zyklus")).toBeInTheDocument();
    expect(screen.getByText("Indiz")).toBeInTheDocument();
    expect(waterfallBars(comparison.waterfall as never)).toEqual([{ label: "modularity", base: 2.75, value: -0.3 }]);
  }, 20_000);
});
