import { describe, expect, it } from "vitest";

import { impactOf } from "./impact";

describe("impactOf", () => {
  it("collects transitive dependents by distance, tests, modules and endpoints", () => {
    // c → b → a; t (test) → a; changing a affects b (1), t (1), c (2).
    const fg = { paths: ["a", "b", "c", "t"], modules: ["m1", "m2"], moduleOf: [0, 0, 1, 0], edges: [[1, 0, 1], [2, 1, 1], [3, 0, 1]] as [number, number, number][], tests: [3], endpoints: { 2: ["endpoint:GET:/x"] }, cochange: { 0: [{ index: 2, probability: 0.6 }] } };
    expect(impactOf(fg, "a")).toEqual({
      dependents: [{ path: "b", distance: 1 }, { path: "t", distance: 1 }, { path: "c", distance: 2 }],
      cochange: [{ path: "c", probability: 0.6 }],
      modules: ["m1", "m2"],
      tests: ["t"],
      endpoints: ["endpoint:GET:/x"],
    });
  });
});
