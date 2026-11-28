import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, ShieldCheck } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import { API_BASE, apiGet, apiSend, type Schemas } from "../../lib/api";
import { formatDateTime, formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { Badge, Button, Card, CardHeader, ErrorState, LoadingState, PageHeader } from "../../ui";

type Methodology = Schemas["MethodologyView"];
type LlmView = Schemas["LlmUsageView"];
type ExportOut = Schemas["ExportOut"];
type ExportType = Schemas["ExportIn"]["type"];

/** Jinja title templates of rules are not for display; fall back to the one-liner. */
const ruleTitle = (r: Schemas["RuleSummary"]) => (r.title.includes("{%") || r.title.includes("{{") ? r.oneLiner : r.title);

/** `/methodology` (FE-11): every metric with definition, formula, thresholds, sources; determinism, safety, robustness, calibration, AI cost, coverage. */
export default function MethodologyPage() {
  const { t } = useTranslation("methodology");
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useView<Methodology>(ctx.analysisId, "view.methodology", { retry: false });
  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card>
          <CardHeader title={t("promise.title")} />
          <p className="flex items-start gap-2 text-small text-fg">
            <ShieldCheck aria-hidden className="mt-0.5 size-5 shrink-0 text-success-text" />
            {data.securityPromise}
          </p>
          <p className="mt-3 text-small text-fg-secondary">{data.determinism}</p>
        </Card>
        <RobustnessCard analysisId={ctx.analysisId} robustness={data.robustness ?? null} />
        <Card>
          <CardHeader title={t("calibration.title")} />
          <dl className="grid grid-cols-3 gap-2 text-center">
            {(["precisionAt10", "lift", "spearmanRho"] as const).map((k) => (
              <div key={k} className="rounded-md bg-surface-subtle p-2">
                <dt className="text-caption text-fg-secondary">{t(`calibration.${k}`)}</dt>
                <dd className="text-h3 tabular-nums text-fg">{k === "precisionAt10" ? formatPercent(data.calibration?.[k] ?? null) : formatNumber(data.calibration?.[k] ?? null, 2)}</dd>
              </div>
            ))}
          </dl>
          {data.calibration?.statement ? <p className="mt-2 text-small text-fg-secondary">{data.calibration.statement}</p> : null}
        </Card>
      </div>
      <LlmCard analysisId={ctx.analysisId} usage={data.llmUsage} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <CoverageCard coverage={data.coverage} />
        <Card>
          <CardHeader title={t("data.title")} />
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-small">
            {Object.entries(data.toolVersions ?? {}).map(([tool, version]) => (
              <div key={tool} className="contents">
                <dt className="font-mono text-fg-secondary">{tool}</dt>
                <dd className="font-mono text-fg">{version}</dd>
              </div>
            ))}
          </dl>
          {data.dataSnapshots.length ? (
            <ul className="mt-3 space-y-0.5 text-caption text-fg-secondary">
              {data.dataSnapshots.map((s) => (
                <li key={s.id}>{t("data.snapshot", { source: s.source, date: formatDateTime(s.fetchedAt) })}</li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-caption text-fg-secondary">{t("data.noSnapshots")}</p>
          )}
          <Exports analysisId={ctx.analysisId} />
        </Card>
      </div>
      <MetricCatalog data={data} />
      <Card>
        <CardHeader title={t("rules.title")} subtitle={t("rules.count", { count: data.rules.length })} />
        <ul className="grid grid-cols-1 gap-x-6 gap-y-1 text-small md:grid-cols-2">
          {data.rules.map((r) => (
            <li key={r.id} className="flex gap-2">
              <code className="w-20 shrink-0 font-mono text-caption text-fg-secondary">{r.id}</code>
              <span className="text-fg">
                {ruleTitle(r)} <span className="text-caption text-fg-secondary">({t(`common:dimension.${r.dimension}`, { defaultValue: r.dimension })})</span>
              </span>
            </li>
          ))}
        </ul>
      </Card>
      <Card>
        <CardHeader title={t("literature.title")} />
        <ol className="space-y-1 text-small">
          {data.literature.map((l) => (
            <li key={l.id} id={`lit-${l.id}`}>
              <code className="mr-2 font-mono text-caption text-fg-secondary">[{l.id}]</code>
              {l.citation}
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}

function RobustnessCard({ analysisId, robustness }: { analysisId: string; robustness: Schemas["Robustness"] | null }) {
  const { t } = useTranslation("methodology");
  const check = useMutation({ mutationFn: () => apiSend<{ jobId: string }>("POST", `/analyses/${analysisId}/robustness-check`) });
  const r = robustness as (Schemas["Robustness"] & { top10Jaccard?: number | null }) | null;
  return (
    <Card>
      <CardHeader title={t("robustness.title")} subtitle={t("robustness.subtitle")} />
      {r ? (
        <div className="space-y-1 text-small">
          <Badge tone={r.reportHashEqual && (r.top10Jaccard ?? 1) === 1 ? "success" : "warning"}>{t("robustness.jaccard", { value: formatNumber(r.top10Jaccard ?? null, 2) })}</Badge>
          <p className="text-fg-secondary">
            {r.reportHashEqual ? t("robustness.identical") : t("robustness.different")} · {formatDateTime(r.checkedAt)}
          </p>
        </div>
      ) : (
        <p className="text-small text-fg-secondary">{t("robustness.none")}</p>
      )}
      <Button size="sm" className="mt-3" onClick={() => check.mutate()} disabled={check.isPending || check.isSuccess}>
        {check.isSuccess ? t("robustness.queued") : t("robustness.start")}
      </Button>
      {check.error ? <p className="mt-2 text-caption text-danger-text">{check.error.message}</p> : null}
    </Card>
  );
}

function LlmCard({ analysisId, usage }: { analysisId: string; usage: Schemas["LlmUsageSummary"] }) {
  const { t } = useTranslation("methodology");
  const view = useView<LlmView>(analysisId, "view.llm_usage", { retry: false, enabled: !usage.enabled });
  const cacheShare = usage.calls ? usage.cachedCalls / usage.calls : null;
  return (
    <Card>
      <CardHeader title={t("llm.title")} subtitle={usage.enabled ? t("llm.enabled", { provider: usage.provider ?? "–" }) : t("llm.disabled")} />
      <dl className="grid grid-cols-2 gap-2 md:grid-cols-6">
        {[
          [t("llm.tokens"), formatNumber(usage.inputTokens + usage.outputTokens)],
          [t("llm.cost"), `${formatNumber(usage.costEur, 2)} €`],
          [t("llm.cache"), formatPercent(cacheShare)],
          [t("llm.share"), formatPercent(usage.findingsWithLlmShare)],
          [t("llm.rejected"), formatNumber(usage.rejected)],
          [t("llm.preview"), `${formatNumber(usage.previewEstimatedCostEur, 2)} €`],
        ].map(([label, value]) => (
          <div key={label} className="rounded-md bg-surface-subtle p-2">
            <dt className="text-caption text-fg-secondary">{label}</dt>
            <dd className="text-h3 tabular-nums text-fg">{value}</dd>
          </div>
        ))}
      </dl>
      {!usage.enabled && view.data?.previews.length ? (
        <details className="mt-3 text-small">
          <summary className="cursor-pointer text-link">{t("llm.previews", { count: view.data.previews.length })}</summary>
          <ul className="mt-2 space-y-2">
            {view.data.previews.map((p) => (
              <li key={`${p.fingerprint}-${p.purpose}`} className="rounded-md border border-border p-2">
                <p className="text-caption text-fg-secondary">
                  {p.purpose} · {p.templateId} v{p.templateVersion} · {t("llm.estimate", { tokens: p.estimatedInputTokens + p.estimatedOutputTokens, cost: formatNumber(p.estimatedCostEur, 4) })}
                </p>
                <pre className="mt-1 max-h-40 overflow-auto rounded-sm bg-code-bg p-2 font-mono text-caption text-code-fg">{JSON.stringify(p.request, null, 2)}</pre>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </Card>
  );
}

function CoverageCard({ coverage }: { coverage: Schemas["CoverageSummary"] }) {
  const { t } = useTranslation("methodology");
  return (
    <Card>
      <CardHeader title={t("coverage.title")} subtitle={t("coverage.imports", { rate: formatPercent(coverage.importResolutionRate ?? null) })} />
      <table className="w-full text-small">
        <thead>
          <tr className="text-left text-caption text-fg-secondary">
            <th className="font-normal">{t("coverage.language")}</th>
            <th className="font-normal">{t("coverage.tier")}</th>
            <th className="text-right font-normal">{t("coverage.files")}</th>
            <th className="text-right font-normal">{t("coverage.loc")}</th>
          </tr>
        </thead>
        <tbody>
          {coverage.languages.map((l) => (
            <tr key={l.language} className="border-t border-border">
              <td className="py-1">{l.language}</td>
              <td>
                <Badge tone={l.tier === "precise" ? "success" : l.tier === "broad" ? "info" : "neutral"}>{t(`coverage.tiers.${l.tier}`, { defaultValue: l.tier })}</Badge>
              </td>
              <td className="text-right tabular-nums">{l.files}</td>
              <td className="text-right tabular-nums">{formatNumber(l.codeLines)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {coverage.gaps.length ? (
        <ul className="mt-3 space-y-0.5 text-caption">
          {coverage.gaps.map((g) => (
            <li key={g.stepId} className="text-warning-text">
              {g.stepId} ({g.moduleId.toUpperCase()}): {t(`common:status.${g.status}`, { defaultValue: g.status })} – {g.reason}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-caption text-fg-secondary">{t("coverage.noGaps")}</p>
      )}
      {coverage.missingRepos.length ? <p className="mt-2 text-caption text-warning-text">{t("coverage.missingRepos", { repos: coverage.missingRepos.join(", ") })}</p> : null}
    </Card>
  );
}

function MetricCatalog({ data }: { data: Methodology }) {
  const { t } = useTranslation("methodology");
  const [q, setQ] = useState("");
  const thresholds = useMemo(() => {
    const map = new Map<string, Schemas["ThresholdView"][]>();
    for (const th of data.thresholds) map.set(th.metricId, [...(map.get(th.metricId) ?? []), th]);
    return map;
  }, [data.thresholds]);
  const needle = q.trim().toLowerCase();
  const metrics = data.metrics.filter((m) => !needle || `${m.id} ${m.name} ${m.definition}`.toLowerCase().includes(needle));
  return (
    <Card>
      <CardHeader
        title={t("metrics.title")}
        subtitle={t("metrics.count", { count: data.metrics.length })}
        actions={<input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("metrics.search")} aria-label={t("metrics.search")} className="h-8 w-56 rounded-sm border border-border bg-surface px-2 text-small" />}
      />
      <ul className="divide-y divide-border">
        {metrics.map((m) => (
          <li key={m.id} id={`metric-${m.id}`} className="py-2 text-small">
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="font-semibold text-fg">{m.name}</span>
              <code className="font-mono text-caption text-fg-secondary">{m.id}</code>
              <span className="text-caption text-fg-secondary">{m.module.toUpperCase()}</span>
              {m.status !== "stable" ? <Badge tone="warning">{m.status}</Badge> : null}
            </div>
            <p className="text-fg-secondary">{m.definition}</p>
            <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 text-caption">
              {m.formula ? (
                <>
                  <dt className="text-fg-secondary">{t("common:why.formula")}</dt>
                  <dd className="font-mono text-fg">{m.formula}</dd>
                </>
              ) : null}
              {thresholds.get(m.id)?.map((th) => (
                <div key={`${th.metricId}-${String(th.value)}`} className="contents">
                  <dt className="text-fg-secondary">{t("common:why.threshold")}</dt>
                  <dd className="text-fg">
                    {String(th.value)} – {th.description} <span className="text-fg-secondary">({th.source})</span>
                  </dd>
                </div>
              ))}
              <dt className="text-fg-secondary">{t("common:why.source")}</dt>
              <dd className="text-fg">
                {m.source}
                {m.tool ? ` · ${m.tool}` : ""}
              </dd>
              {m.whyImportant ? (
                <>
                  <dt className="text-fg-secondary">{t("common:why.important")}</dt>
                  <dd className="text-fg">{m.whyImportant}</dd>
                </>
              ) : null}
            </dl>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** SARIF and report downloads via the export jobs (`POST /analyses/{aid}/exports` → poll → download). */
function Exports({ analysisId }: { analysisId: string }) {
  const { t } = useTranslation("methodology");
  const [exportId, setExportId] = useState<string | null>(null);
  const start = useMutation({
    mutationFn: (type: ExportType) => apiSend<ExportOut>("POST", `/analyses/${analysisId}/exports`, { type }),
    onSuccess: (out) => setExportId(out.id),
  });
  const status = useQuery({
    queryKey: ["export", exportId],
    queryFn: () => apiGet<ExportOut>(`/exports/${exportId}`),
    enabled: Boolean(exportId),
    refetchInterval: (q) => (q.state.data && ["succeeded", "failed"].includes(q.state.data.status) ? false : 1500),
  });
  return (
    <div id="exports" className="mt-4 space-y-2">
      <p className="text-caption text-fg-secondary">{t("exports.title")}</p>
      <div className="flex flex-wrap gap-2">
        {(["sarif", "report_html", "report_pdf", "report_md"] as const).map((type) => (
          <Button key={type} size="sm" onClick={() => start.mutate(type)} disabled={start.isPending}>
            <Download aria-hidden />
            {t(`exports.${type}`)}
          </Button>
        ))}
      </div>
      {status.data?.status === "succeeded" ? (
        <a href={status.data.downloadUrl ?? `${API_BASE}/exports/${status.data.id}/download`} className="text-small font-semibold text-link hover:underline">
          {t("exports.download")}
        </a>
      ) : exportId ? (
        <p className="text-caption text-fg-secondary">{t("exports.running", { status: status.data?.status ?? "queued" })}</p>
      ) : null}
      {start.error ? <p className="text-caption text-danger-text">{start.error.message}</p> : null}
    </div>
  );
}
