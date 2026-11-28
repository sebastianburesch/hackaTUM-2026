import { describe, expect, it } from "vitest";

import { buildRunModel } from "./progress";

describe("buildRunModel", () => {
  it("folds step events into stages, snapshot progress and cache hit rate", () => {
    const model = buildRunModel(
      [
        { event: "snapshot_started", data: { index: 6, total: 28 } },
        { event: "step_finished", data: { step: "repo.files", stage: 1, head: false, status: "cached" } },
        { event: "step_finished", data: { step: "repo.files", stage: 1, head: false, status: "succeeded" } },
        { event: "step_finished", data: { step: "repo.files", stage: 1, head: true, status: "succeeded", duration_ms: 120 } },
        { event: "stage_finished", data: { stage: 1 } },
        { event: "step_started", data: { step: "parse.syntax", stage: 2, module: "backbone", head: true } },
      ],
      [],
      "running",
    );
    expect(model.snapshot).toEqual({ index: 7, total: 28 });
    expect(model.cacheHitRate).toBe(0.5);
    expect(model.stages.map((s) => s.state).slice(0, 3)).toEqual(["done", "running", "pending"]);
    expect(model.steps.find((s) => s.step === "repo.files")?.durationMs).toBe(120);
  });
});
