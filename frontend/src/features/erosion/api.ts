/** Erosion forensics (CCR-0142): query hooks and helpers shared by the page and the drawer line. */
import { useQuery } from "@tanstack/react-query";

import { apiGet, type Schemas } from "../../lib/api";

export type ErosionReport = Schemas["ErosionReport"];
export type ErosionObject = Schemas["ErosionObject"];
export type Certificate = Schemas["FindingOrigin"];
export type OriginCommit = Schemas["OriginCommit"];

export const EROSION_RULES = new Set(["ARCH-001", "ARCH-002", "ARCH-003", "ARCH-007"]);

const immutable = { staleTime: Number.POSITIVE_INFINITY, gcTime: 30 * 60_000, retry: false } as const;

export function useErosionReport(aid: string) {
  return useQuery({ queryKey: ["erosion", aid], queryFn: () => apiGet<ErosionReport>(`/analyses/${aid}/erosion`), ...immutable });
}

export function useErosionObject(aid: string, fingerprint: string | null) {
  return useQuery({
    queryKey: ["erosion", aid, fingerprint],
    queryFn: () => apiGet<ErosionObject>(`/analyses/${aid}/erosion/${fingerprint}`),
    enabled: Boolean(fingerprint),
    ...immutable,
  });
}

/** `module:order` → `order`, `file:src/a/B.java` → `B.java`. */
export function nodeLabel(id: string): string {
  const rest = id.includes(":") ? id.slice(id.indexOf(":") + 1) : id;
  return id.startsWith("file:") ? (rest.split("/").pop() ?? rest) : rest;
}

/** The birth used for the numbers: the lineage when exact, else the current shape when exact. */
export function birthOf(obj: ErosionObject): Certificate | null {
  if (obj.lineage?.status === "exact") return obj.lineage;
  return obj.currentForm.status === "exact" ? obj.currentForm : null;
}

/** Template variables of a claim, with the kind label added. */
export function claimVars(obj: ErosionObject, kind: string): Record<string, string | number> {
  return { ...(obj.claimParams as Record<string, string | number>), kind };
}
