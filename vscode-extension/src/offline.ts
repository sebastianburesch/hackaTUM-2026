/**
 * Offline source (EX-04) [POC]: a local `findings.json` (FindingPageOut/list of findings as served by the API) or a
 * SARIF 2.1.0 file (EX-02 output) instead of the server.
 */
import type { EditorFinding, Severity } from "./model";

interface ApiSpan {
  path: string;
  startLine: number;
  endLine: number;
}

interface ApiFinding {
  fingerprint: string;
  ruleId: string;
  title: string;
  summary?: string;
  severity: Severity;
  dimension?: string;
  effort?: string | null;
  facts?: { label: string }[];
  impact?: { dimension: string; fromGrade: string; toGrade: string }[] | null;
  judgement?: { text?: string } | null;
  primarySpan?: ApiSpan | null;
  occurrences?: ApiSpan[];
}

export function fromApiFinding(f: ApiFinding, rank: number | null): EditorFinding {
  const impact = f.impact?.find((i) => i.dimension !== "overall") ?? f.impact?.[0];
  const spans = [f.primarySpan, ...(f.occurrences ?? [])].filter((s): s is ApiSpan => Boolean(s)).map((s) => ({ path: s.path, startLine: s.startLine, endLine: s.endLine }));
  return {
    fingerprint: f.fingerprint,
    rank,
    ruleId: f.ruleId,
    title: f.title,
    summary: f.summary ?? "",
    severity: f.severity,
    dimension: f.dimension ?? "",
    effort: f.effort ?? null,
    facts: (f.facts ?? []).map((x) => x.label),
    impact: impact ? `${impact.dimension} ${impact.fromGrade} → ${impact.toGrade}` : null,
    judgement: f.judgement?.text ?? null,
    spans,
  };
}

const SARIF_LEVEL: Record<string, Severity> = { error: "high", warning: "medium", note: "low", none: "info" };

interface SarifResult {
  ruleId?: string;
  level?: string;
  message?: { text?: string };
  partialFingerprints?: Record<string, string>;
  properties?: { severity?: Severity; rank?: number; title?: string };
  locations?: { physicalLocation?: { artifactLocation?: { uri?: string }; region?: { startLine?: number; endLine?: number } } }[];
}

export function parseOffline(text: string): EditorFinding[] {
  const data = JSON.parse(text) as unknown;
  if (data && typeof data === "object" && "runs" in data) {
    const runs = (data as { runs: { results?: SarifResult[] }[] }).runs;
    return runs.flatMap((run) =>
      (run.results ?? []).map((r, i) => {
        const spans = (r.locations ?? []).flatMap((l) => {
          const uri = l.physicalLocation?.artifactLocation?.uri;
          const start = l.physicalLocation?.region?.startLine;
          return uri && start ? [{ path: decodeURIComponent(uri), startLine: start, endLine: l.physicalLocation?.region?.endLine ?? start }] : [];
        });
        return {
          fingerprint: r.partialFingerprints?.reposcope ?? Object.values(r.partialFingerprints ?? {})[0] ?? `${r.ruleId ?? "rule"}-${i}`,
          rank: r.properties?.rank ?? null,
          ruleId: r.ruleId ?? "",
          title: r.properties?.title ?? r.message?.text ?? r.ruleId ?? "",
          summary: r.message?.text ?? "",
          severity: r.properties?.severity ?? SARIF_LEVEL[r.level ?? "warning"] ?? "medium",
          dimension: "",
          effort: null,
          facts: [],
          impact: null,
          judgement: null,
          spans,
        };
      }),
    );
  }
  const page = data as { items?: ApiFinding[]; ranks?: number[] } | ApiFinding[];
  const items = Array.isArray(page) ? page : (page.items ?? []);
  const ranks = Array.isArray(page) ? [] : (page.ranks ?? []);
  return items.map((f, i) => fromApiFinding(f, ranks[i] ?? null));
}
