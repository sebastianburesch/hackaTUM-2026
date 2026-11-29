import { describe, expect, it } from "vitest";

import { switchPath } from "./AnalysisSwitcher";

describe("repository switcher", () => {
  it("keeps the current page when switching between the system and a repository", () => {
    expect(switchPath("/projects/p/a/sys/hotspots", "p", { analysisId: "be", kind: "repo" })).toBe("/projects/p/a/be/hotspots");
    expect(switchPath("/projects/p/a/be/quality/", "p", { analysisId: "sys", kind: "system" })).toBe("/projects/p/a/sys/quality");
    expect(switchPath("/projects/p/a/sys", "p", { analysisId: "fe", kind: "repo" })).toBe("/projects/p/a/fe");
  });

  it("falls back to the overview for pages the target analysis does not have", () => {
    expect(switchPath("/projects/p/a/sys/system", "p", { analysisId: "be", kind: "repo" })).toBe("/projects/p/a/be");
    expect(switchPath("/projects/p/a/be/compare", "p", { analysisId: "sys", kind: "system" })).toBe("/projects/p/a/sys");
    expect(switchPath("/projects/p/a/be/erosion", "p", { analysisId: "sys", kind: "system" })).toBe("/projects/p/a/sys");
  });
});
