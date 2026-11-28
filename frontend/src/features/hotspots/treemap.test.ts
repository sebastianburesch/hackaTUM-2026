import { describe, expect, it } from "vitest";

import { squarify } from "./treemap";

describe("squarify", () => {
  it("fills the box exactly and keeps areas proportional to values", () => {
    const rects = squarify(
      [
        { id: "a", value: 6 },
        { id: "b", value: 6 },
        { id: "c", value: 4 },
        { id: "d", value: 3 },
        { id: "e", value: 1 },
      ],
      { x: 0, y: 0, w: 60, h: 40 },
    );
    const area = rects.reduce((s, r) => s + r.w * r.h, 0);
    expect(area).toBeCloseTo(2400, 6);
    const a = rects.find((r) => r.id === "a");
    expect((a?.w ?? 0) * (a?.h ?? 0)).toBeCloseTo(720, 6);
    for (const r of rects) expect(r.x + r.w).toBeLessThanOrEqual(60 + 1e-9);
  });
});
