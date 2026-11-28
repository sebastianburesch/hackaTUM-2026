/** Shared model of the extension: findings reduced to what the editor needs (no vscode import – unit-testable). */
export type Severity = "info" | "low" | "medium" | "high" | "critical";
export const SEVERITIES: Severity[] = ["info", "low", "medium", "high", "critical"];

export interface Span {
  path: string;
  startLine: number;
  endLine: number;
}

export interface EditorFinding {
  fingerprint: string;
  rank: number | null;
  ruleId: string;
  title: string;
  summary: string;
  severity: Severity;
  dimension: string;
  effort: string | null;
  facts: string[];
  impact: string | null;
  judgement: string | null;
  spans: Span[];
}

export function atLeast(severity: Severity, min: Severity): boolean {
  return SEVERITIES.indexOf(severity) >= SEVERITIES.indexOf(min);
}

/** Findings by repository-relative path (each occurrence once). */
export function byPath(findings: EditorFinding[]): Map<string, { finding: EditorFinding; span: Span }[]> {
  const map = new Map<string, { finding: EditorFinding; span: Span }[]>();
  for (const finding of findings) {
    for (const span of finding.spans) {
      const list = map.get(span.path) ?? [];
      list.push({ finding, span });
      map.set(span.path, list);
    }
  }
  for (const list of map.values()) list.sort((a, b) => a.span.startLine - b.span.startLine || (a.finding.rank ?? 999) - (b.finding.rank ?? 999));
  return map;
}

/** "RepoScope #3 · Hotspot · Komplexität 34 · Aufwand M" */
export function codeLensTitle(f: EditorFinding): string {
  return ["RepoScope", f.rank ? `#${f.rank}` : null, f.title, f.facts[0] ?? null, f.effort ? `Aufwand ${f.effort}` : null].filter(Boolean).join(" · ");
}
