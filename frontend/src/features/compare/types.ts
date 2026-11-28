/** `ComparisonOut.data` is untyped in the OpenAPI (dict); mirror of `app/domain/models/comparison.py` (camelCase). */
import type { Dimension, Grade } from "../../lib/api";

export interface ComparisonSide {
  analysisId: string;
  commitSha: string | null;
  commitDate: string | null;
  grade: Grade | null;
  score: number | null;
}

export interface MetricDelta {
  metricId: string;
  entityId: string;
  base: number | null;
  head: number | null;
  delta: number | null;
  relative?: number | null;
  withinNoise: boolean;
  significant?: boolean | null;
  pValue?: number | null;
}

export interface FindingDelta {
  fingerprint: string;
  ruleId: string;
  status: "new" | "resolved" | "persisting" | "changed";
  title: string;
  facts: string[];
}

export interface EraSignal {
  id: string;
  label: string;
  before: number | null;
  after: number | null;
  direction: "better" | "worse" | "neutral" | null;
  evidence: string;
  isIndication: boolean;
}

export interface Comparison {
  base: ComparisonSide;
  head: ComparisonSide;
  preset: string | null;
  verdict: { kind: "improved" | "worsened" | "mixed" | "unchanged"; significant: boolean; reasoning: string; reasoningProvenance: "template" | "llm" };
  waterfall: { baseRating: number; headRating: number; items: { dimension: Dimension; weight: number; deltaRating: number; contribution: number }[] };
  dimensionDeltas: MetricDelta[];
  metricDeltas: MetricDelta[];
  findings: FindingDelta[];
  architecture: {
    addedEdges: string[];
    removedEdges: string[];
    changedEdges: string[];
    newCycles: string[];
    resolvedCycles: string[];
    newViolations: string[];
    resolvedViolations: string[];
    propagationCostDelta: number | null;
    edgeSetJaccardDistance: number | null;
    driftClass: "refactoring" | "erosion" | "restructuring" | "stable";
  };
  era: { windowBefore: [string, string]; windowAfter: [string, string]; signals: EraSignal[] } | null;
  moduleTable: MetricDelta[];
  compareUrl: string | null;
}

/** Waterfall bars: invisible base + visible delta per dimension; the contributions sum exactly to Δoverall. */
export function waterfallBars(w: Comparison["waterfall"]): { label: string; base: number; value: number }[] {
  let running = w.baseRating;
  const bars = w.items.map((item) => {
    const start = running;
    running += item.contribution;
    return { label: item.dimension, base: Math.min(start, running), value: item.contribution };
  });
  return bars;
}
