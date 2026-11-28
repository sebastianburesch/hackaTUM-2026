/** Prepared example queries (FE-16) on `metrics(node, level, metric, value, pct, step)` and CSV export. */
export interface Example {
  id: string;
  needsB?: boolean;
  sql: string;
}

export const EXAMPLES: Example[] = [
  {
    id: "complexityChurn",
    sql: `-- Top 20 Dateien nach Komplexität × Churn
SELECT node,
       max(value) FILTER (WHERE metric = 'ccn_sum')       AS complexity,
       max(value) FILTER (WHERE metric = 'revisions_12m') AS churn,
       complexity * churn                                  AS risk
FROM metrics
WHERE level = 'file'
GROUP BY node
HAVING complexity IS NOT NULL AND churn IS NOT NULL
ORDER BY risk DESC
LIMIT 20;`,
  },
  {
    id: "modules",
    sql: `-- Alle Kennzahlen auf Modulebene
SELECT node AS module, metric, value, pct
FROM metrics
WHERE level = 'module'
ORDER BY module, metric;`,
  },
  {
    id: "overview",
    sql: `-- Welche Kennzahlen gibt es?
SELECT level, metric, count(*) AS entities, round(avg(value), 3) AS mean, max(value) AS max
FROM metrics
GROUP BY level, metric
ORDER BY level, metric;`,
  },
  {
    id: "testRatioTrend",
    needsB: true,
    sql: `-- Module mit sinkender Test-Ratio (metrics_b = Vergleichsanalyse)
SELECT a.node AS module, b.value AS before, a.value AS after, a.value - b.value AS delta
FROM metrics a JOIN metrics_b b USING (node, level, metric)
WHERE a.level = 'module' AND a.metric = 'test_ratio' AND a.value < b.value
ORDER BY delta;`,
  },
];

function cell(value: unknown): string {
  if (value === null || value === undefined) return "";
  const text = typeof value === "object" ? JSON.stringify(value) : String(value);
  return /[",\n;]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

/** RFC 4180 CSV (comma, CRLF). */
export function toCsv(columns: string[], rows: Record<string, unknown>[]): string {
  return [columns.map(cell).join(","), ...rows.map((r) => columns.map((c) => cell(r[c])).join(","))].join("\r\n");
}
