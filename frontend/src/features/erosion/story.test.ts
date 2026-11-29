/** Erosion page logic (CCR-0142): plain facts, evidence reasons, life-line geometry, and no causal wording. */
import texts from "../../locales/en/erosion.json";
import type { ErosionObject, OriginCommit } from "./api";
import { factsOf, reasonOf, sideNames, timelineOf } from "./story";

const commit = (date: string, sha = "a"): OriginCommit => ({ sha: sha.repeat(40).slice(0, 40), date, authorId: "", subject: `fix ${date}`, url: null });

function erosion(overrides: Partial<ErosionObject> = {}): ErosionObject {
  const born = commit("2023-02-01T00:00:00Z", "b");
  return {
    fingerprint: "0".repeat(16),
    ruleId: "ARCH-001",
    kind: "module_cycle",
    nodes: ["module:order", "module:payment"],
    currentForm: { fingerprint: "0".repeat(16), status: "exact", confidence: "high", commit: born, pr: { number: 12, url: null }, notes: [] },
    lineage: null,
    growth: [],
    sides: [["src/order/A.java"], ["src/payment/B.java"]],
    cost: {
      boundaryFixesAfter: 3,
      fixesAfter: 4,
      boundaryFixesBefore: 0,
      fixesBefore: 0,
      exposureAfter: 40,
      exposureBefore: 10,
      rateAfter: 7.5,
      rrBefore: null,
      rrControl: null,
      boundaryShareAfter: 0.5,
      controlFiles: 0,
    },
    fixes: [
      { commit: commit("2024-01-01T00:00:00Z", "c"), boundary: true },
      { commit: commit("2023-06-01T00:00:00Z", "d"), boundary: false },
    ],
    claim: "descriptive",
    claimParams: { date: "2023-02-01", n: 3, fixes: 4 },
    ...overrides,
  } as ErosionObject;
}

function strings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (value && typeof value === "object") return Object.values(value).flatMap(strings);
  return [];
}

describe("erosion story", () => {
  it("never uses causal wording", () => {
    for (const text of strings(texts)) expect(text).not.toMatch(/\b(caus\w*|cost\w*|blame\w*|fault\w*)\b/i);
  });

  it("states the facts in plain terms", () => {
    const facts = factsOf(erosion({ growth: [{ snapshot: commit("2023-06-01T00:00:00Z"), nodesBefore: 2, nodesAfter: 3 }] }));
    expect(facts.birth?.date).toBe("2023-02-01T00:00:00Z");
    expect(facts.pr?.number).toBe(12);
    expect(facts.grew).toEqual({ from: 2, to: 3 });
    expect([facts.boundaryFixes, facts.allFixes]).toEqual([3, 4]);
    expect(sideNames(erosion())).toEqual(["order", "payment"]);
  });

  it("explains every evidence level", () => {
    expect(reasonOf(erosion())).toBe("fewFixes");
    expect(reasonOf(erosion({ cost: { ...(erosion().cost as NonNullable<ErosionObject["cost"]>), boundaryFixesAfter: 9 } }))).toBe("notSignificant");
    expect(reasonOf(erosion({ claim: "strong" }))).toBe("strong");
    expect(reasonOf(erosion({ cost: null, claim: "unknown" }))).toBe("noBirth");
    for (const reason of ["strong", "moderate", "fewFixes", "notSignificant", "noBirth"]) expect(texts.reason).toHaveProperty(reason);
  });

  it("lays out the life line from the comparison period to HEAD", () => {
    const line = timelineOf(erosion(), "2025-02-01T00:00:00Z");
    expect(line).not.toBeNull();
    if (!line) return;
    // birth after the ≤ 24-month comparison period: 2 years before, 2 years after → in the middle
    expect(line.beforeEnd).toBeCloseTo(50, 0);
    expect(line.markers[0]).toMatchObject({ kind: "birth" });
    expect(line.ticks.map((t) => t.boundary)).toEqual([false, true]);
    expect(line.ticks.every((t) => t.at > line.beforeEnd && t.at <= 100)).toBe(true);
    expect(line.years.map((y) => y.label)).toEqual(["2022", "2023", "2024"].filter((y) => line.years.some((l) => l.label === y)));
  });

  it("has no life line without an exact birth", () => {
    expect(timelineOf(erosion({ currentForm: { ...erosion().currentForm, status: "window", commit: null } }), null)).toBeNull();
  });
});
