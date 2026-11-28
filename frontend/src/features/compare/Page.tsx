import { useMutation, useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { ArrowDownRight, ArrowUpRight, ExternalLink, Minus, Shuffle } from "lucide-react";
import { useEffect, useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router";

import { apiGet, apiSend, type Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatDate, formatNumber, formatSigned, shortSha } from "../../lib/format";
import { useProject } from "../../lib/queries";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Badge, Button, Card, CardHeader, ChartFrame, EmptyState, ErrorState, GradeBadge, LoadingState, PageHeader, SegmentedControl } from "../../ui";
import { waterfallBars, type Comparison, type FindingDelta } from "./types";

type Preset = Schemas["ComparePreset"];
type ComparisonOut = Schemas["ComparisonOut"];
type AnalysisSummary = Schemas["AnalysisSummaryOut"];
type Tab = "new" | "resolved" | "changed";

const VERDICT_STYLE = {
  improved: { tone: "bg-success-bg text-success-text", icon: ArrowUpRight },
  worsened: { tone: "bg-danger-bg text-danger-text", icon: ArrowDownRight },
  mixed: { tone: "bg-warning-bg text-warning-text", icon: Shuffle },
  unchanged: { tone: "bg-chip text-fg", icon: Minus },
} as const;

/** `/projects/:pid/compare?base=&head=` or `?preset=` (FE-10): two-handle timeline, verdict, waterfall, diffs, AI-era indicators. */
export default function ComparePage() {
  const { t } = useTranslation("compare");
  const { pid = "" } = useParams();
  const project = useProject(pid);
  const [state, set] = useUrlState(["base", "head", "preset", "cid", "repo", "tab"] as const);
  const repos = project.data?.repos ?? [];
  const repoKey = state.repo ?? (repos.length === 1 ? (repos[0]?.key ?? null) : (repos[0]?.key ?? null));
  const presets = useQuery({ queryKey: ["compare-presets", pid, repoKey], queryFn: () => apiGet<Preset[]>(`/projects/${pid}/compare-presets`, { repo_key: repoKey ?? undefined }), enabled: Boolean(pid) });
  const analyses = useQuery({ queryKey: ["project-analyses", pid], queryFn: () => apiGet<AnalysisSummary[]>(`/projects/${pid}/analyses`), enabled: Boolean(pid) });
  const snapshots = useMemo(
    () =>
      (analyses.data ?? [])
        .filter((a) => a.kind === "repo" && a.status === "succeeded" && a.commitSha && (!repoKey || a.repoKey === repoKey))
        .sort((a, b) => (a.commitDate ?? "").localeCompare(b.commitDate ?? "")),
    [analyses.data, repoKey],
  );

  const start = useMutation({
    mutationFn: (body: Schemas["ComparisonIn"]) => apiSend<Schemas["ComparisonAccepted"]>("POST", `/projects/${pid}/comparisons`, body),
    onSuccess: (out) => set({ cid: out.comparisonId }, { replace: true }),
  });
  const comparison = useQuery({
    queryKey: ["comparison", state.cid],
    queryFn: () => apiGet<ComparisonOut>(`/comparisons/${state.cid}`),
    enabled: Boolean(state.cid),
    refetchInterval: (q) => (q.state.data && ["succeeded", "failed", "cancelled"].includes(q.state.data.status) ? false : 2000),
  });

  // Start a comparison when the URL names one but no result id is known yet (deep link from timeline, tour, overview).
  const wanted = state.preset ? `p:${state.preset}` : state.base && state.head ? `s:${state.base}:${state.head}` : null;
  useEffect(() => {
    if (!wanted || state.cid || start.isPending || start.isError) return;
    start.mutate({
      base: state.preset ? { preset: state.preset } : { sha: state.base },
      head: state.preset ? { preset: state.preset } : { sha: state.head },
      repoKey,
      system: false,
    });
  }, [wanted, state.cid, state.preset, state.base, state.head, repoKey, start]);

  const choose = (change: Record<string, string | null>) => {
    start.reset();
    set({ cid: null, ...change });
  };

  const data = comparison.data?.status === "succeeded" ? (comparison.data.data as unknown as Comparison) : null;

  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      <Card className="space-y-4">
        {repos.length > 1 ? (
          <label className="inline-flex items-center gap-2 text-small text-fg">
            {t("repo")}
            <select value={repoKey ?? ""} onChange={(e) => choose({ repo: e.target.value, base: null, head: null })} className="h-8 rounded-sm border border-border bg-surface px-2">
              {repos.map((r) => (
                <option key={r.key} value={r.key}>
                  {r.key}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        <div className="flex flex-wrap gap-2" role="group" aria-label={t("presets")}>
          {(presets.data ?? []).map((p) => (
            <button
              key={p.id}
              type="button"
              disabled={!p.available}
              title={p.reason ?? undefined}
              aria-pressed={state.preset === p.id}
              onClick={() => choose({ preset: p.id, base: null, head: null })}
              className={cn("rounded-full border px-3 py-1 text-small disabled:opacity-50", state.preset === p.id ? "border-accent-500 bg-accent-400 text-brand-900" : "border-border text-fg")}
            >
              {p.label}
            </button>
          ))}
          {presets.data && !presets.data.length ? <span className="text-small text-fg-secondary">{t("noPresets")}</span> : null}
        </div>
        <TwoHandles snapshots={snapshots} base={state.base} head={state.head} onChange={(base, head) => choose({ base, head, preset: null })} />
      </Card>

      {start.error ? <ErrorState error={start.error} /> : null}
      {comparison.error ? <ErrorState error={comparison.error} onRetry={() => void comparison.refetch()} /> : null}
      {!wanted && !state.cid ? <EmptyState title={t("pick")} body={t("pickBody")} /> : null}
      {(start.isPending || (comparison.data && !data && comparison.data.status !== "failed")) && !comparison.error ? (
        <div className="space-y-2">
          <p className="text-small text-fg-secondary">{t("running", { status: t(`common:status.${comparison.data?.status ?? "queued"}`, { defaultValue: comparison.data?.status ?? "" }) })}</p>
          <LoadingState rows={3} />
        </div>
      ) : null}
      {comparison.data?.status === "failed" ? <ErrorState error={new Error(t("failed"))} /> : null}
      {data ? <Result data={data} tab={(state.tab as Tab | null) ?? "new"} onTab={(tab) => set({ tab: tab === "new" ? null : tab }, { replace: true })} /> : null}
    </div>
  );
}

function TwoHandles({ snapshots, base, head, onChange }: { snapshots: AnalysisSummary[]; base: string | null; head: string | null; onChange: (base: string, head: string) => void }) {
  const { t } = useTranslation("compare");
  if (snapshots.length < 2) return <p className="text-small text-fg-secondary">{t("fewSnapshots")}</p>;
  const shas = snapshots.map((s) => s.commitSha ?? "");
  const bi = Math.max(0, shas.indexOf(base ?? ""));
  const hiRaw = shas.indexOf(head ?? "");
  const hi = hiRaw < 0 ? shas.length - 1 : hiRaw;
  const label = (i: number) => `${formatDate(snapshots[i]?.commitDate)} · ${shortSha(shas[i])}`;
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
      <label className="text-small text-fg">
        {t("base")}: <span className="font-mono text-caption">{label(bi)}</span>
        <input type="range" min={0} max={shas.length - 1} value={bi} onChange={(e) => onChange(shas[Math.min(Number(e.target.value), hi - 1)] ?? "", shas[hi] ?? "")} className="mt-1 w-full" aria-label={t("base")} />
      </label>
      <label className="text-small text-fg">
        {t("head")}: <span className="font-mono text-caption">{label(hi)}</span>
        <input type="range" min={0} max={shas.length - 1} value={hi} onChange={(e) => onChange(shas[bi] ?? "", shas[Math.max(Number(e.target.value), bi + 1)] ?? "")} className="mt-1 w-full" aria-label={t("head")} />
      </label>
    </div>
  );
}

function Result({ data, tab, onTab }: { data: Comparison; tab: Tab; onTab: (tab: Tab) => void }) {
  const { t } = useTranslation("compare");
  const style = VERDICT_STYLE[data.verdict.kind];
  const Icon = style.icon;
  const groups: Record<Tab, FindingDelta[]> = {
    new: data.findings.filter((f) => f.status === "new"),
    resolved: data.findings.filter((f) => f.status === "resolved"),
    changed: data.findings.filter((f) => f.status === "changed"),
  };
  return (
    <div className="space-y-4">
      <section role="status" className={cn("flex flex-wrap items-start gap-4 rounded-md p-5", style.tone)}>
        <Icon aria-hidden className="size-8 shrink-0" />
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-h2">
            {t(`verdict.${data.verdict.kind}`)}
            <span className="ml-2 text-small font-normal">{data.verdict.significant ? t("significant") : t("notSignificant")}</span>
          </p>
          <p className="text-small">{data.verdict.reasoning}</p>
        </div>
        <div className="flex items-center gap-2">
          <GradeBadge grade={data.base.grade} size="md" />
          <span aria-hidden>→</span>
          <GradeBadge grade={data.head.grade} size="md" />
        </div>
      </section>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <WaterfallChart data={data} />
        </div>
        <Card>
          <CardHeader title={t("arch.title")} subtitle={t(`drift.${data.architecture.driftClass}`)} />
          <ArchDiff data={data} />
        </Card>
      </div>

      <section aria-label={t("deltas")} className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {data.dimensionDeltas.map((d) => (
          <Card key={d.metricId} className="p-3">
            <p className="text-overline uppercase text-fg-secondary">{t(`common:dimension.${d.metricId}`, { defaultValue: d.metricId })}</p>
            <p className={cn("text-kpi tabular-nums", (d.delta ?? 0) > 0 ? "text-success-text" : (d.delta ?? 0) < 0 ? "text-danger-text" : "text-fg")}>{formatSigned(d.delta, 1)}</p>
            <p className="text-caption text-fg-secondary">
              {formatNumber(d.base, 0)} → {formatNumber(d.head, 0)}
              {d.withinNoise ? ` · ${t("noise")}` : ""}
            </p>
          </Card>
        ))}
      </section>

      <Card>
        <SegmentedControl<Tab> label={t("findings.label")} value={tab} onChange={onTab} options={(["new", "resolved", "changed"] as const).map((k) => ({ value: k, label: `${t(`findings.${k}`)} (${groups[k].length})` }))} />
        <FindingList items={groups[tab]} />
      </Card>

      {data.era ? <EraPanel era={data.era} /> : null}

      {data.compareUrl ? (
        <a href={data.compareUrl} target="_blank" rel="noreferrer noopener">
          <Button>
            {t("github")}
            <ExternalLink aria-hidden />
          </Button>
        </a>
      ) : null}
    </div>
  );
}

function WaterfallChart({ data }: { data: Comparison }) {
  const { t } = useTranslation("compare");
  const bars = waterfallBars(data.waterfall);
  const option = useMemo<EChartsOption>(
    () =>
      ({
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
        xAxis: { type: "category", data: [t("wf.base"), ...bars.map((b) => t(`common:dimension.${b.label}`)), t("wf.head")] },
        yAxis: { type: "value", min: (v: { min: number }) => Math.floor(v.min * 10) / 10 - 0.1 },
        series: [
          { type: "bar", stack: "w", itemStyle: { color: "transparent" }, emphasis: { disabled: true }, data: [0, ...bars.map((b) => b.base), 0] },
          {
            type: "bar",
            stack: "w",
            label: { show: true, position: "top", formatter: (p: { dataIndex: number; value: number }) => (p.dataIndex === 0 || p.dataIndex === bars.length + 1 ? formatNumber(p.value, 2) : formatSigned(bars[p.dataIndex - 1]?.value ?? 0, 2)) },
            data: [data.waterfall.baseRating, ...bars.map((b) => Math.abs(b.value)), data.waterfall.headRating],
          },
        ],
      }) as unknown as EChartsOption,
    [bars, data.waterfall, t],
  );
  const top = [...bars].sort((a, b) => Math.abs(b.value) - Math.abs(a.value)).slice(0, 3);
  const summary = t("wf.summary", {
    from: formatNumber(data.waterfall.baseRating, 2),
    to: formatNumber(data.waterfall.headRating, 2),
    top: top.map((b) => `${t(`common:dimension.${b.label}`)} ${formatSigned(b.value, 2)}`).join(", "),
  });
  return <ChartFrame title={t("wf.title")} subtitle={t("wf.subtitle")} option={option} summary={summary} explanation={t("wf.explain")} height={280} />;
}

function ArchDiff({ data }: { data: Comparison }) {
  const { t } = useTranslation("compare");
  const a = data.architecture;
  const rows: { key: string; items: string[]; tone: string }[] = [
    { key: "added", items: a.addedEdges, tone: "text-success-text" },
    { key: "removed", items: a.removedEdges, tone: "text-fg-secondary line-through" },
    { key: "newCycles", items: a.newCycles, tone: "text-danger-text" },
    { key: "newViolations", items: a.newViolations, tone: "text-danger-text" },
    { key: "resolvedCycles", items: a.resolvedCycles, tone: "text-success-text" },
  ];
  return (
    <div className="space-y-2 text-small">
      <p className="text-fg-secondary">
        {t("arch.pc", { delta: formatSigned(a.propagationCostDelta === null ? null : a.propagationCostDelta * 100, 1) })}
        {a.edgeSetJaccardDistance !== null ? ` · ${t("arch.jaccard", { value: formatNumber(a.edgeSetJaccardDistance, 2) })}` : ""}
      </p>
      {rows.map((r) =>
        r.items.length ? (
          <div key={r.key}>
            <p className="text-caption text-fg-secondary">{t(`arch.${r.key}`, { count: r.items.length })}</p>
            <ul className={cn("font-mono text-caption", r.tone)}>
              {r.items.slice(0, 8).map((e) => (
                <li key={e}>{e.replace(/module:/g, "")}</li>
              ))}
            </ul>
          </div>
        ) : null,
      )}
    </div>
  );
}

function FindingList({ items }: { items: FindingDelta[] }) {
  const { t } = useTranslation("compare");
  const drawer = useDrawerState();
  if (!items.length) return <p className="mt-3 text-small text-fg-secondary">{t("findings.none")}</p>;
  return (
    <ul className="mt-3 divide-y divide-border">
      {items.map((f) => (
        <li key={f.fingerprint} className="py-2 text-small">
          <button type="button" onClick={() => drawer.openFinding(f.fingerprint)} className="text-left text-link hover:underline" disabled={f.status === "resolved"}>
            {f.title}
          </button>
          <span className="ml-2 font-mono text-caption text-fg-secondary">{f.ruleId}</span>
          {f.facts.length ? <p className="text-caption text-fg-secondary">{f.facts.join(" · ")}</p> : null}
        </li>
      ))}
    </ul>
  );
}

function EraPanel({ era }: { era: NonNullable<Comparison["era"]> }) {
  const { t } = useTranslation("compare");
  return (
    <Card>
      <CardHeader
        title={t("era.title")}
        subtitle={t("era.subtitle", { before: `${formatDate(era.windowBefore[0])} – ${formatDate(era.windowBefore[1])}`, after: `${formatDate(era.windowAfter[0])} – ${formatDate(era.windowAfter[1])}` })}
      />
      <ul className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {era.signals.map((s) => (
          <li key={s.id} className="rounded-md border border-border p-3">
            <div className="flex items-center justify-between gap-2">
              <p className="text-small font-semibold text-fg">{s.label}</p>
              {s.isIndication ? <Badge tone="warning">{t("era.indication")}</Badge> : null}
            </div>
            <p className="mt-1 text-small tabular-nums text-fg">
              {formatNumber(s.before, 2)} → {formatNumber(s.after, 2)}
              {s.direction ? <span className="ml-2 text-caption text-fg-secondary">({t(`era.dir.${s.direction}`)})</span> : null}
            </p>
            <p className="mt-1 text-caption text-fg-secondary">{s.evidence}</p>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-caption text-fg-secondary">{t("era.note")}</p>
    </Card>
  );
}
