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
    expect(model.snapshot).toEqual({ index: 6, total: 28 });
    expect(model.cacheHitRate).toBe(0.5);
    expect(model.stages.map((s) => s.state).slice(0, 3)).toEqual(["done", "running", "pending"]);
    expect(model.steps.find((s) => s.step === "repo.files")?.durationMs).toBe(120);
  });

  it("does not count historic snapshot steps (identified by their sha) as HEAD progress", () => {
    const head = "aaaa";
    const model = buildRunModel(
      [
        { event: "step_finished", data: { step: "repository.fetch", stage: 1, status: "succeeded", snapshot: head } },
        { event: "step_finished", data: { step: "parse.syntax", stage: 2, status: "succeeded", snapshot: "bbbb" } },
        { event: "step_finished", data: { step: "analyze.cycles", stage: 5, status: "succeeded", snapshot: "bbbb" } },
      ],
      [{ stage: 5, counts: { succeeded: 40 } }],
      "running",
      head,
    );
    expect(model.historyActive).toBe(true);
    expect(model.snapshot).toEqual({ index: 1, total: 0 });
    expect(model.stages.map((s) => s.state)).toEqual(["pending", "pending", "pending", "pending", "pending", "pending", "pending"]);
    expect(model.stages[4]?.counts).toEqual({});
    expect(model.steps.map((s) => s.step)).toEqual(["repository.fetch"]);
  });
});
