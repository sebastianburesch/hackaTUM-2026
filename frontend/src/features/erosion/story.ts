/**
 * Pure presentation logic of the erosion page: the plain-language facts of one erosion, why its evidence level is
 * what it is, and the geometry of its life-line timeline (birth, growth, every bug fix since, the period before).
 */
import { birthOf, nodeLabel, type ErosionObject, type OriginCommit } from "./api";

const DAY = 86_400_000;
const MAX_BEFORE_DAYS = 730;

export type Evidence = "clear" | "hint" | "numbers" | "unclear";
export type Reason = "strong" | "moderate" | "fewFixes" | "notSignificant" | "noBirth";

export const EVIDENCE: Record<ErosionObject["claim"], Evidence> = { strong: "clear", moderate: "hint", descriptive: "numbers", unknown: "unclear" };

export interface Facts {
  birth: OriginCommit | null;
  pr: { number: number; url?: string | null } | null;
  /** The erosion existed in a smaller shape before its current one. */
  grew: { from: number; to: number } | null;
  sinceAtLeast: string | null;
  boundaryFixes: number | null;
  allFixes: number | null;
  rrBefore: number | null;
  rrControl: number | null;
}

export function factsOf(obj: ErosionObject): Facts {
  const birth = birthOf(obj);
  const first = obj.growth[0];
  const last = obj.growth[obj.growth.length - 1];
  return {
    birth: birth?.commit ?? null,
    pr: birth?.pr ?? null,
    grew: first && last ? { from: first.nodesBefore, to: last.nodesAfter } : null,
    sinceAtLeast: birth ? null : (obj.currentForm.window?.[1].date ?? (typeof obj.claimParams?.date === "string" ? obj.claimParams.date : null)),
    boundaryFixes: obj.cost?.boundaryFixesAfter ?? null,
    allFixes: obj.cost?.fixesAfter ?? null,
    rrBefore: obj.cost?.rrBefore ?? null,
    rrControl: obj.cost?.rrControl ?? null,
  };
}

/** Why the evidence level is what it is (one sentence each in `erosion.json` → `reason.*`). */
export function reasonOf(obj: ErosionObject): Reason {
  if (obj.claim === "strong" || obj.claim === "moderate") return obj.claim;
  if (!obj.cost) return "noBirth";
  return obj.cost.boundaryFixesAfter < 5 ? "fewFixes" : "notSignificant";
}

/** Human names of the sides: modules for module cycles, file names for file cycles, uses/used for violations. */
export function sideNames(obj: ErosionObject): string[] {
  return obj.sides.map((paths, i) => {
    if (obj.kind === "module_cycle") return nodeLabel(obj.nodes[i] ?? paths[0] ?? "");
    if (obj.kind === "file_cycle") return nodeLabel(`file:${paths[0] ?? ""}`);
    return i === 0 ? "source" : "target";
  });
}

export interface Tick {
  at: number;
  boundary: boolean;
  commit: OriginCommit;
}

export interface Marker {
  at: number;
  kind: "birth" | "growth";
  date: string;
  label?: string;
}

export interface Timeline {
  start: number;
  end: number;
  /** Share of the axis covered by the comparison period before the birth (0–100). */
  beforeEnd: number;
  markers: Marker[];
  ticks: Tick[];
  years: { label: string; at: number }[];
}

/** Axis from the start of the comparison period (≤ 24 months before the birth) to HEAD; positions in percent. */
export function timelineOf(obj: ErosionObject, headDate: string | null): Timeline | null {
  const birth = birthOf(obj)?.commit;
  if (!birth) return null;
  const born = Date.parse(birth.date);
  const latest = Math.max(born, ...obj.fixes.map((f) => Date.parse(f.commit.date)), ...obj.growth.map((g) => Date.parse(g.snapshot.date)));
  const end = Math.max(headDate ? Date.parse(headDate) : latest, latest);
  const start = born - Math.min(end - born, MAX_BEFORE_DAYS * DAY);
  const span = Math.max(end - start, DAY);
  const at = (t: number) => Math.min(100, Math.max(0, ((t - start) / span) * 100));
  const years: { label: string; at: number }[] = [];
  for (let y = new Date(start).getUTCFullYear() + 1; y <= new Date(end).getUTCFullYear(); y++) years.push({ label: String(y), at: at(Date.UTC(y, 0, 1)) });
  return {
    start,
    end,
    beforeEnd: at(born),
    markers: [
      { at: at(born), kind: "birth", date: birth.date },
      ...obj.growth.map((g) => ({ at: at(Date.parse(g.snapshot.date)), kind: "growth" as const, date: g.snapshot.date, label: `${g.nodesBefore}→${g.nodesAfter}` })),
    ],
    ticks: obj.fixes.map((f) => ({ at: at(Date.parse(f.commit.date)), boundary: f.boundary, commit: f.commit })).sort((a, b) => a.at - b.at),
    years: years.filter((y) => y.at > 4 && y.at < 96),
  };
}
