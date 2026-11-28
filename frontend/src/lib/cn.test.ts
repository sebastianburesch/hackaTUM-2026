import { cn } from "./cn";

describe("cn", () => {
  it("keeps token font sizes next to colour classes", () => {
    expect(cn("text-display", "text-grade-c")).toBe("text-display text-grade-c");
    expect(cn("text-h3 text-fg")).toBe("text-h3 text-fg");
  });

  it("lets later font sizes and colours win", () => {
    expect(cn("text-small", "text-h1")).toBe("text-h1");
    expect(cn("text-fg", "text-fg-secondary")).toBe("text-fg-secondary");
  });
});
