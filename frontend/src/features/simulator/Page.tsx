import { ArrowLeft } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { Schemas } from "../../lib/api";
import { formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, LoadingState, PageHeader, SegmentedControl } from "../../ui";
import { candidates as computeCandidates, edgeKey, metrics, type SimGraph, type SimMetrics } from "./sim";

type FileGraph = Schemas["CompactFileGraph"];
const SCENARIOS = ["10", "25", "50", "100", "all"] as const;
type Scenario = (typeof SCENARIOS)[number];

/**
 * `/simulator` (FE-09) [POC: Simulator.tsx]: select candidate edges, metrics are recomputed live in the browser on
 * `view.filegraph` ("Wenn wir diese 25 Kanten kappen, sinkt die Propagation Cost von 8,5 % auf 2,6 %").
 */
export default function SimulatorPage() {
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useView<FileGraph>(ctx.analysisId, "view.filegraph", { retry: false });
  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  return <Simulator fg={data} />;
}

function Simulator({ fg }: { fg: FileGraph }) {
  const { t } = useTranslation("simulator");
  const drawer = useDrawerState();
  const [{ k }, set] = useUrlState(["k"] as const);
  const graph: SimGraph = useMemo(() => ({ n: fg.paths.length, edges: fg.edges as [number, number, number][], moduleOf: fg.moduleOf }), [fg]);
  const baseline = useMemo(() => metrics(graph), [graph]);
  const cands = useMemo(() => computeCandidates(graph), [graph]);
  const scenario: Scenario = SCENARIOS.includes(k as Scenario) ? (k as Scenario) : "10";
  const [manual, setManual] = useState<Set<string> | null>(null);
  const scenarioSet = useMemo(() => new Set(cands.slice(0, scenario === "all" ? cands.length : Number(scenario)).map((c) => edgeKey(c.source, c.target))), [cands, scenario]);
  const selected = manual ?? scenarioSet;
  const after = useMemo(() => metrics(graph, selected), [graph, selected]);

  const toggle = (id: string) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setManual(next);
  };
  const pick = (s: Scenario) => {
    setManual(null);
    set({ k: s === "10" ? null : s }, { replace: true });
  };

  if (!cands.length) {
    return (
      <div className="space-y-4">
        <Header />
        <EmptyState title={t("noCycles")} body={t("noCyclesBody", { pc: formatPercent(baseline.propagationCost, 1) })} />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <Header />
      <Card>
        <p className="text-body text-fg" aria-live="polite">
          {t("statement", { count: selected.size, from: formatPercent(baseline.propagationCost, 1), to: formatPercent(after.propagationCost, 1) })}
        </p>
        <SegmentedControl<Scenario> className="mt-3" label={t("scenario")} value={manual ? ("" as Scenario) : scenario} onChange={pick} options={SCENARIOS.map((s) => ({ value: s, label: s === "all" ? t("all") : `k = ${s}` }))} />
        {manual ? (
          <Button size="sm" variant="ghost" className="ml-3" onClick={() => setManual(null)}>
            {t("reset")}
          </Button>
        ) : null}
      </Card>
      <MetricsTable before={baseline} after={after} />
      <Card>
        <CardHeader title={t("candidates.title")} subtitle={t("candidates.subtitle", { count: cands.length })} />
        <ul className="max-h-[480px] divide-y divide-border overflow-y-auto">
          {cands.map((c) => {
            const id = edgeKey(c.source, c.target);
            const from = fg.paths[c.source] ?? String(c.source);
            const to = fg.paths[c.target] ?? String(c.target);
            return (
              <li key={id} className="flex items-center gap-3 py-1.5 text-small">
                <input type="checkbox" checked={selected.has(id)} onChange={() => toggle(id)} aria-label={t("candidates.toggle", { from, to })} />
                <span className="w-8 text-right text-caption text-fg-secondary tabular-nums">{c.rank}</span>
                <span className="min-w-0 flex-1 truncate font-mono text-caption" title={`${from} → ${to}`}>
                  <button type="button" onClick={() => drawer.openEntity(`file:${from}`)} className="text-link hover:underline">
                    {from.split("/").slice(-1)[0]}
                  </button>
                  {" → "}
                  <button type="button" onClick={() => drawer.openEntity(`file:${to}`)} className="text-link hover:underline">
                    {to.split("/").slice(-1)[0]}
                  </button>
                </span>
                {c.crossModule ? (
                  <Badge tone="info">
                    {(fg.modules[fg.moduleOf[c.source] ?? 0] ?? "").replace(/^module:/, "")} → {(fg.modules[fg.moduleOf[c.target] ?? 0] ?? "").replace(/^module:/, "")}
                  </Badge>
                ) : null}
                <span className="text-caption text-fg-secondary">×{formatNumber(c.weight)}</span>
              </li>
            );
          })}
        </ul>
      </Card>
      <p className="text-caption text-fg-secondary">{t("method")}</p>
    </div>
  );
}

function Header() {
  const { t } = useTranslation("simulator");
  return (
    <PageHeader
      title={t("title")}
      subtitle={t("subtitle")}
      actions={
        <Link to="../plan" relative="path">
          <Button>
            <ArrowLeft aria-hidden />
            {t("toPlan")}
          </Button>
        </Link>
      }
    />
  );
}

function MetricsTable({ before, after }: { before: SimMetrics; after: SimMetrics }) {
  const { t } = useTranslation("simulator");
  const rows: { key: keyof SimMetrics; fmt: (v: number) => string }[] = [
    { key: "propagationCost", fmt: (v) => formatPercent(v, 1) },
    { key: "largestCycleSize", fmt: (v) => formatNumber(v) },
    { key: "cycleCount", fmt: (v) => formatNumber(v) },
    { key: "filesInCycles", fmt: (v) => formatNumber(v) },
    { key: "modulesInCycles", fmt: (v) => formatNumber(v) },
  ];
  return (
    <Card>
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-5" aria-label={t("metrics.title")}>
        {rows.map((r) => (
          <div key={r.key} className="rounded-md bg-surface-subtle p-3">
            <dt className="text-caption text-fg-secondary">{t(`metrics.${r.key}`)}</dt>
            <dd className="mt-1 flex items-baseline gap-2 tabular-nums">
              <span className="text-small text-fg-secondary line-through">{r.fmt(before[r.key])}</span>
              <span className="text-kpi text-fg">{r.fmt(after[r.key])}</span>
            </dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
