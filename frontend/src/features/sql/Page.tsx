import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, Play } from "lucide-react";
import { useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import { apiGet, type Schemas } from "../../lib/api";
import { formatDate, formatNumber, shortSha } from "../../lib/format";
import { Badge, Button, Card, CardHeader, DataTable, ErrorState, PageHeader, type Column } from "../../ui";
import type { QueryResult } from "./engine";
import { EXAMPLES, toCsv } from "./queries";

type AnalysisSummary = Schemas["AnalysisSummaryOut"];

/** `/sql` (FE-16): DuckDB-WASM over `metrics.parquet` in the browser, example queries, result table, CSV export. */
export default function SqlPage() {
  const { t } = useTranslation("sql");
  const ctx = useAnalysisCtx();
  const [sql, setSql] = useState(EXAMPLES[0]?.sql ?? "");
  const [compareId, setCompareId] = useState("");
  const analyses = useQuery({ queryKey: ["project-analyses", ctx.projectId], queryFn: () => apiGet<AnalysisSummary[]>(`/projects/${ctx.projectId}/analyses`) });
  const load = useMutation({
    mutationFn: async () => {
      const engine = await import("./engine");
      const rows = await engine.loadAnalysis(ctx.analysisId, "metrics");
      const rowsB = compareId ? await engine.loadAnalysis(compareId, "metrics_b") : null;
      return { rows, rowsB };
    },
  });
  const run = useMutation({
    mutationFn: async (query: string): Promise<QueryResult> => {
      const engine = await import("./engine");
      if (!load.data) await load.mutateAsync();
      return engine.runQuery(query);
    },
  });
  const others = (analyses.data ?? []).filter((a) => a.id !== ctx.analysisId && a.status === "succeeded" && a.kind === ctx.kind);

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      run.mutate(sql);
    }
  };

  const download = () => {
    if (!run.data) return;
    const blob = new Blob([toCsv(run.data.columns, run.data.rows)], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `reposcope-${ctx.analysisId}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const columns: Column<Record<string, unknown>>[] = (run.data?.columns ?? []).map((c) => ({
    key: c,
    header: c,
    render: (r) => (typeof r[c] === "number" ? formatNumber(r[c] as number, Number.isInteger(r[c]) ? 0 : 3) : String(r[c] ?? "–")),
    sortValue: (r) => (typeof r[c] === "number" ? (r[c] as number) : String(r[c] ?? "")),
    align: typeof run.data?.rows[0]?.[c] === "number" ? "right" : "left",
  }));

  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[280px_1fr]">
        <Card className="h-fit space-y-4">
          <div>
            <CardHeader title={t("data.title")} />
            <p className="text-small text-fg">
              <code className="font-mono">metrics</code> – {t("data.current")}
            </p>
            <label className="mt-2 block text-small text-fg">
              <code className="font-mono">metrics_b</code> – {t("data.compare")}
              <select value={compareId} onChange={(e) => setCompareId(e.target.value)} className="mt-1 h-8 w-full rounded-sm border border-border bg-surface px-2">
                <option value="">{t("data.none")}</option>
                {others.map((a) => (
                  <option key={a.id} value={a.id}>
                    {formatDate(a.commitDate)} · {shortSha(a.commitSha)} {a.repoKey ? `· ${a.repoKey}` : ""}
                  </option>
                ))}
              </select>
            </label>
            <Button size="sm" className="mt-2" onClick={() => load.mutate()} disabled={load.isPending}>
              {load.isPending ? t("data.loading") : t("data.load")}
            </Button>
            {load.data ? (
              <p className="mt-2 text-caption text-success-text">
                {t("data.loaded", { rows: formatNumber(load.data.rows) })}
                {load.data.rowsB !== null ? ` · metrics_b ${formatNumber(load.data.rowsB)}` : ""}
              </p>
            ) : null}
            {load.error ? <p className="mt-2 text-caption text-danger-text">{load.error.message}</p> : null}
          </div>
          <div>
            <p className="mb-1 text-overline uppercase text-fg-secondary">{t("examples.title")}</p>
            <ul className="space-y-1">
              {EXAMPLES.map((ex) => (
                <li key={ex.id}>
                  <button type="button" onClick={() => setSql(ex.sql)} className="text-left text-small text-link hover:underline">
                    {t(`examples.${ex.id}`)}
                  </button>
                  {ex.needsB ? <Badge className="ml-1">metrics_b</Badge> : null}
                </li>
              ))}
            </ul>
          </div>
          <p className="text-caption text-fg-secondary">{t("schema")}</p>
        </Card>
        <div className="min-w-0 space-y-4">
          <Card>
            <label className="block">
              <span className="sr-only">{t("editor")}</span>
              <textarea
                value={sql}
                onChange={(e) => setSql(e.target.value)}
                onKeyDown={onKey}
                spellCheck={false}
                aria-label={t("editor")}
                className="h-56 w-full resize-y rounded-md border border-border bg-code-bg p-3 font-mono text-small text-code-fg"
              />
            </label>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <Button variant="primary" onClick={() => run.mutate(sql)} disabled={run.isPending || !sql.trim()}>
                <Play aria-hidden />
                {run.isPending ? t("running") : t("run")}
              </Button>
              <span className="text-caption text-fg-secondary">{t("shortcut")}</span>
              {run.data ? (
                <>
                  <span className="ml-auto text-caption text-fg-secondary">{t("result", { rows: run.data.rows.length, ms: run.data.ms })}</span>
                  <Button size="sm" onClick={download}>
                    <Download aria-hidden />
                    CSV
                  </Button>
                </>
              ) : null}
            </div>
          </Card>
          {run.error ? <ErrorState error={run.error} /> : null}
          {run.data ? (
            <Card>
              <DataTable rows={run.data.rows.map((r, i) => ({ ...r, __row: i }))} columns={columns} rowKey={(r) => String(r.__row)} caption={t("resultCaption")} />
            </Card>
          ) : null}
        </div>
      </div>
    </div>
  );
}
