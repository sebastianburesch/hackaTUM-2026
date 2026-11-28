import { describe, expect, it } from "vitest";

import { candidates, edgeKey, metrics, type SimGraph } from "./sim";

// 0 ⇄ 1 (modules a/b) and 2 → 0; propagation cost: reach(0)={0,1}, reach(1)={0,1}, reach(2)={0,1,2} → 7/9.
const graph: SimGraph = { n: 3, moduleOf: [0, 1, 1], edges: [[0, 1, 1], [1, 0, 2], [2, 0, 1]] };

describe("simulator", () => {
  it("computes cycle metrics and propagation cost", () => {
    expect(metrics(graph)).toEqual({ propagationCost: 7 / 9, largestCycleSize: 2, cycleCount: 1, filesInCycles: 2, modulesInCycles: 2 });
  });

  it("breaks the cycle with the first candidate", () => {
    const [first] = candidates(graph);
    expect(first).toMatchObject({ rank: 1, crossModule: true });
    const after = metrics(graph, new Set([edgeKey(first?.source ?? -1, first?.target ?? -1)]));
    expect(after.cycleCount).toBe(0);
    expect(after.propagationCost).toBeLessThan(7 / 9);
  });
});
