/**
 * Compare (FE-10): two analysed commits of this analysis side by side – verdict, score waterfall per area, metric
 * deltas grouped by topic (coloured by better / worse), architecture diff, finding changes and AI-era signals.
 * Computed on request from the stored snapshots (no new analysis run), cached on the server.
 */
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Minus, TrendingDown, TrendingUp } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import { apiGet, type Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatDate, formatNumber, formatPercent } from "../../lib/format";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Badge, Card, CardHeader, EmptyState, ErrorState, LoadingState, PageHeader, ScoreBadge, ui } from "../../ui";

type Options = Schemas["CompareOptions"];
type Snapshot = Schemas["CompareSnapshot"];
type Comparison = Schemas["Comparison"];
type MetricDelta = Schemas["MetricDelta"];
type FindingDelta = Schemas["FindingDelta"];

const GROUP_LABEL: Record<string, string> = {
  history: "History",
  size: "Size",
  dependencies: "Dependencies",
  structure: "Structure",
  architecture: "Architecture",
  design: "Design",
  complexity: "Complexity",
  change: "Change behaviour",
  knowledge: "Knowledge",
  quality: "Quality",
  tests: "Tests",
  security: "Security",
  contracts: "Contracts",
  other: "Other",
};
const VERDICT_TONE = { improved: "success", worsened: "danger", mixed: "warning", unchanged: "neutral" } as const;
const VERDICT_LABEL = { improved: "Improved", worsened: "Worsened", mixed: "Mixed", unchanged: "Unchanged" } as const;

const snapshotLabel = (s: Snapshot) => `${formatDate(s.date)} · ${s.sha.slice(0, 7)}${s.isHead ? " (HEAD)" : ""}${s.label ? ` · ${s.label}` : ""}`;

function formatValue(value: number | null | undefined, unit: string | null | undefined): string {
  if (value === null || value === undefined) return "–";
  if (unit === "ratio") return formatPercent(value, 1);
  return formatNumber(value, Math.abs(value) >= 100 || Number.isInteger(value) ? 0 : 2);
}

function formatDelta(m: MetricDelta): string {
  if (m.delta === null || m.delta === undefined) return "–";
  const sign = m.delta > 0 ? "+" : m.delta < 0 ? "−" : "±";
  const abs = Math.abs(m.delta);
  return m.unit === "ratio" ? `${sign}${formatNumber(abs * 100, 1)} pp` : `${sign}${formatNumber(abs, abs >= 100 || Number.isInteger(abs) ? 0 : 2)}`;
}

export default function ComparePage() {
  const ctx = useAnalysisCtx();
  const options = useQuery({ queryKey: ["compare-options", ctx.analysisId], queryFn: () => apiGet<Options>(`/analyses/${ctx.analysisId}/compare/options`), staleTime: 60_000 });
  const [state, set] = useUrlState(["base", "head"] as const);

  if (options.isLoading) return <LoadingState rows={3} />;
  if (options.error || !options.data) return <ErrorState error={options.error} onRetry={() => void options.refetch()} />;
  const snapshots = [...options.data.snapshots].sort((a, b) => a.date.localeCompare(b.date));
  if (snapshots.length < 2)
    return (
      <div className="space-y-4">
        <PageHeader title="Compare" />
        <EmptyState title="Nothing to compare yet" body="This analysis has only one analysed commit. Analyses with history contain several snapshots that can be compared." />
      </div>
    );
  const head = snapshots.find((s) => s.sha === state.head) ?? snapshots.find((s) => s.isHead) ?? snapshots[snapshots.length - 1];
  const base = snapshots.find((s) => s.sha === state.base && s.sha !== head?.sha) ?? snapshots.find((s) => s.sha !== head?.sha);
  if (!head || !base) return null;
  const pick = (key: "base" | "head", sha: string) => set({ [key]: sha }, { replace: true });

  return (
    <div className="space-y-4">
      <PageHeader title="Compare" subtitle="Two analysed commits of this repository side by side" />
      <Card className="space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <SnapshotSelect label="Base (older)" value={base.sha} snapshots={snapshots} onChange={(sha) => pick("base", sha)} />
          <ArrowRight aria-hidden className="mb-2 size-5 text-fg-secondary" />
          <SnapshotSelect label="Head (newer)" value={head.sha} snapshots={snapshots} onChange={(sha) => pick("head", sha)} />
        </div>
        {options.data.presets.length ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-caption text-fg-secondary">Quick picks:</span>
            {options.data.presets.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => set({ base: p.baseSha, head: p.headSha }, { replace: true })}
                className={cn("rounded-full border px-3 py-0.5 text-caption", p.baseSha === base.sha && p.headSha === head.sha ? "border-brand-700 bg-brand-700 text-brand-50" : "border-border text-fg hover:bg-surface-subtle")}
              >
                {p.label}
              </button>
            ))}
          </div>
        ) : null}
      </Card>
      <ComparisonBody analysisId={ctx.analysisId} base={base.sha} head={head.sha} />
    </div>
  );
}

function SnapshotSelect({ label, value, snapshots, onChange }: { label: string; value: string; snapshots: Snapshot[]; onChange: (sha: string) => void }) {
  return (
    <div className="flex min-w-64 flex-col gap-1">
      <span className="text-caption text-fg-secondary">{label}</span>
      <ui.Select label={label} value={value} onValueChange={onChange} options={[...snapshots].reverse().map((s) => ({ value: s.sha, label: `${snapshotLabel(s)}${s.score !== null && s.score !== undefined ? ` · score ${Math.round(s.score)}` : ""}` }))} />
    </div>
  );
}

function ComparisonBody({ analysisId, base, head }: { analysisId: string; base: string; head: string }) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["compare", analysisId, base, head],
    queryFn: () => apiGet<Comparison>(`/analyses/${analysisId}/compare`, { base, head }),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
  if (isLoading) return <LoadingState rows={5} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  return (
    <div className="space-y-4">
      <VerdictCard data={data} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <WaterfallCard data={data} />
        <FindingsCard data={data} />
      </div>
      <ArchitectureCard data={data} />
      <MetricsCard deltas={data.metricDeltas} />
      {data.era?.signals.length ? <EraCard data={data} /> : null}
    </div>
  );
}

function VerdictCard({ data }: { data: Comparison }) {
  const delta = data.head.score !== null && data.base.score !== null ? data.head.score - data.base.score : null;
  return (
    <Card className="flex flex-wrap items-center gap-6">
      <div className="flex items-center gap-3">
        <div className="text-center">
          <ScoreBadge score={data.base.score} size="lg" />
          <p className="mt-1 font-mono text-caption text-fg-secondary">{data.base.commitSha?.slice(0, 7) ?? "base"}</p>
        </div>
        <ArrowRight aria-hidden className="size-6 text-fg-secondary" />
        <div className="text-center">
          <ScoreBadge score={data.head.score} size="lg" />
          <p className="mt-1 font-mono text-caption text-fg-secondary">{data.head.commitSha?.slice(0, 7) ?? "head"}</p>
        </div>
      </div>
      <div className="min-w-0 flex-1 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={VERDICT_TONE[data.verdict.kind]}>{VERDICT_LABEL[data.verdict.kind]}</Badge>
          {delta !== null ? (
            <span className={cn("text-h3 tabular-nums", delta > 0 ? "text-success-text" : delta < 0 ? "text-danger-text" : "text-fg")}>
              {delta > 0 ? "+" : delta < 0 ? "−" : "±"}
              {formatNumber(Math.abs(delta), 1)} points
            </span>
          ) : null}
          {!data.verdict.significant ? <Badge tone="neutral">within noise</Badge> : null}
          {data.compareUrl ? (
            <a href={data.compareUrl} target="_blank" rel="noreferrer noopener" className="text-small text-link hover:underline">
              View diff on the hosting provider
            </a>
          ) : null}
        </div>
        <p className="text-body text-fg">{data.verdict.reasoning}</p>
      </div>
    </Card>
  );
}

function WaterfallCard({ data }: { data: Comparison }) {
  const { t } = useTranslation();
  const items = [...data.waterfall.items].sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution));
  const max = Math.max(1e-9, ...items.map((i) => Math.abs(i.contribution)));
  return (
    <Card>
      <CardHeader title="What moved the score" subtitle={`Contribution of each area to the change of the overall score (${formatNumber(data.waterfall.baseScore, 1)} → ${formatNumber(data.waterfall.headScore, 1)})`} />
      <ul className="space-y-2">
        {items.map((i) => (
          <li key={i.dimension} className="grid grid-cols-[8rem_1fr_1fr_4.5rem] items-center gap-2 text-small" title={`Area score ${i.deltaScore >= 0 ? "+" : ""}${formatNumber(i.deltaScore, 1)} × weight ${formatPercent(i.weight)}`}>
            <span className="truncate text-fg">{t(`dimension.${i.dimension}`)}</span>
            <span className="flex h-3 justify-end">{i.contribution < 0 ? <span className="h-3 rounded-l-sm bg-danger-text" style={{ width: `${(Math.abs(i.contribution) / max) * 100}%` }} /> : null}</span>
            <span className="flex h-3 border-l border-border">{i.contribution > 0 ? <span className="h-3 rounded-r-sm bg-success-text" style={{ width: `${(i.contribution / max) * 100}%` }} /> : null}</span>
            <span className={cn("text-right tabular-nums", i.contribution > 0 ? "text-success-text" : i.contribution < 0 ? "text-danger-text" : "text-fg-secondary")}>
              {i.contribution > 0 ? "+" : i.contribution < 0 ? "−" : "±"}
              {formatNumber(Math.abs(i.contribution), 1)}
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function FindingsCard({ data }: { data: Comparison }) {
  const drawer = useDrawerState();
  const [status, setStatus] = useState<FindingDelta["status"]>("new");
  const counts = data.findingCounts ?? { new: 0, resolved: 0, changed: 0, persisting: 0 };
  const items = data.findings.filter((f) => f.status === status);
  const [page, setPage] = useState(0);
  const pages = Math.max(1, Math.ceil(items.length / 8));
  const current = Math.min(page, pages - 1);
  return (
    <Card>
      <CardHeader title="Findings" subtitle="Matched across both commits (renames and moved code included)" />
      <ui.Tabs value={status} onValueChange={(v) => { setStatus(v as FindingDelta["status"]); setPage(0); }}>
        <ui.TabsList>
          <ui.TabsTrigger value="new">New ({counts.new})</ui.TabsTrigger>
          <ui.TabsTrigger value="resolved">Resolved ({counts.resolved})</ui.TabsTrigger>
          <ui.TabsTrigger value="changed">Changed ({counts.changed})</ui.TabsTrigger>
          <ui.TabsTrigger value="persisting">Unchanged ({counts.persisting})</ui.TabsTrigger>
        </ui.TabsList>
      </ui.Tabs>
      <div className="mt-3 space-y-2">
        {items.length ? (
          <>
            <ul className="divide-y divide-border">
              {items.slice(current * 8, (current + 1) * 8).map((f) => (
                <li key={`${f.status}:${f.fingerprint}`} className="py-1.5">
                  <button type="button" disabled={f.status === "resolved"} onClick={() => drawer.openFinding(f.fingerprint)} className="w-full text-left text-small enabled:hover:underline">
                    <span className="font-mono text-caption text-fg-secondary">{f.ruleId}</span> <span className={f.status === "resolved" ? "text-fg line-through" : "text-link"}>{f.title}</span>
                    {f.severity ? <span className="ml-2 text-caption text-fg-secondary">{f.severity}</span> : null}
                  </button>
                  {f.facts.length ? <p className="text-caption text-fg-secondary">{f.facts.join(" · ")}</p> : null}
                </li>
              ))}
            </ul>
            <ui.Pagination page={current} pages={pages} onPage={setPage} />
          </>
        ) : (
          <p className="text-small text-fg-secondary">None.</p>
        )}
      </div>
    </Card>
  );
}

function ArchitectureCard({ data }: { data: Comparison }) {
  const { t } = useTranslation("architecture");
  const a = data.architecture;
  const style = (s: string | null | undefined, c: number | null | undefined) => (s ? `${t(`style.name.${s}`, { defaultValue: s })}${c !== null && c !== undefined ? ` (${formatPercent(c)})` : ""}` : "–");
  const lists: [string, string[], "success" | "danger" | "neutral"][] = [
    ["New cycles", a.newCycles, "danger"],
    ["New violations", a.newViolations, "danger"],
    ["Added modules", a.addedModules, "neutral"],
    ["Removed modules", a.removedModules, "neutral"],
    ["Added dependencies", a.addedEdges, "neutral"],
    ["Removed dependencies", a.removedEdges, "success"],
  ];
  return (
    <Card>
      <CardHeader title="Architecture" subtitle={`Drift class: ${a.driftClass}`} />
      <dl className="mb-3 grid grid-cols-1 gap-2 text-small sm:grid-cols-3">
        <div>
          <dt className="text-caption text-fg-secondary">Best-matching template</dt>
          <dd className="text-fg">
            {style(a.baseStyle, a.baseStyleConfidence)} → {style(a.headStyle, a.headStyleConfidence)}
          </dd>
        </div>
        <div>
          <dt className="text-caption text-fg-secondary">Dependency structure changed</dt>
          <dd className="text-fg">{a.edgeSetJaccardDistance === null || a.edgeSetJaccardDistance === undefined ? "–" : formatPercent(a.edgeSetJaccardDistance)}</dd>
        </div>
        <div>
          <dt className="text-caption text-fg-secondary">Propagation cost change</dt>
          <dd className="text-fg">{a.propagationCostDelta === null || a.propagationCostDelta === undefined ? "–" : `${a.propagationCostDelta > 0 ? "+" : ""}${formatNumber(a.propagationCostDelta * 100, 1)} pp`}</dd>
        </div>
      </dl>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        {lists.map(([title, items, tone]) => (
          <div key={title}>
            <p className="mb-1 text-caption font-semibold text-fg-secondary">
              {title} <Badge tone={items.length ? tone : "neutral"}>{items.length}</Badge>
            </p>
            {items.length ? (
              <ul className="max-h-32 space-y-0.5 overflow-auto font-mono text-caption text-fg">
                {items.slice(0, 50).map((x) => (
                  <li key={x} className="truncate" title={x}>
                    {x.replace(/module:/g, "")}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ))}
      </div>
    </Card>
  );
}

function MetricsCard({ deltas }: { deltas: MetricDelta[] }) {
  const [changedOnly, setChangedOnly] = useState(true);
  const groups = useMemo(() => {
    const rows = deltas.filter((m) => !changedOnly || (m.delta !== null && m.delta !== undefined && Math.abs(m.delta) > 1e-9));
    const by = new Map<string, MetricDelta[]>();
    for (const m of rows) by.set(m.group ?? "other", [...(by.get(m.group ?? "other") ?? []), m]);
    return [...by.entries()].sort((a, b) => (GROUP_LABEL[a[0]] ?? a[0]).localeCompare(GROUP_LABEL[b[0]] ?? b[0]));
  }, [deltas, changedOnly]);
  const better = deltas.filter((m) => m.improved === true).length;
  const worse = deltas.filter((m) => m.improved === false).length;
  return (
    <Card>
      <CardHeader
        title="Metrics"
        subtitle={`${better} better · ${worse} worse · ${deltas.length} compared`}
        actions={<ui.Switch checked={changedOnly} onCheckedChange={setChangedOnly} label="Changed only" />}
      />
      {groups.length ? (
        <ui.Table>
          <ui.TableHeader>
            <ui.TableRow>
              <ui.TableHead>Metric</ui.TableHead>
              <ui.TableHead className="text-right">Base</ui.TableHead>
              <ui.TableHead className="text-right">Head</ui.TableHead>
              <ui.TableHead className="text-right">Change</ui.TableHead>
            </ui.TableRow>
          </ui.TableHeader>
          <ui.TableBody>
            {groups.flatMap(([group, rows]) => [
              <ui.TableRow key={`g:${group}`} className="bg-surface-subtle hover:bg-surface-subtle">
                <ui.TableCell colSpan={4} className="py-1.5 text-overline uppercase text-fg-secondary">
                  {GROUP_LABEL[group] ?? group}
                </ui.TableCell>
              </ui.TableRow>,
              ...rows.map((m) => {
                const Icon = m.improved === true ? TrendingUp : m.improved === false ? TrendingDown : Minus;
                return (
                  <ui.TableRow key={`${m.metricId}:${m.entityId}`}>
                    <ui.TableCell>
                      {m.name ?? m.metricId}
                      {m.withinNoise ? <span className="ml-2 text-caption text-fg-secondary">within noise</span> : null}
                    </ui.TableCell>
                    <ui.TableCell className="text-right tabular-nums">{formatValue(m.base, m.unit)}</ui.TableCell>
                    <ui.TableCell className="text-right tabular-nums">{formatValue(m.head, m.unit)}</ui.TableCell>
                    <ui.TableCell className={cn("text-right tabular-nums", m.improved === true ? "text-success-text" : m.improved === false ? "text-danger-text" : "text-fg-secondary")}>
                      <span className="inline-flex items-center gap-1">
                        <Icon aria-label={m.improved === true ? "better" : m.improved === false ? "worse" : "neutral"} className="size-3.5" />
                        {formatDelta(m)}
                      </span>
                    </ui.TableCell>
                  </ui.TableRow>
                );
              }),
            ])}
          </ui.TableBody>
        </ui.Table>
      ) : (
        <p className="text-small text-fg-secondary">No metric changed between the two commits.</p>
      )}
    </Card>
  );
}

function EraCard({ data }: { data: Comparison }) {
  const signals = data.era?.signals ?? [];
  return (
    <Card>
      <CardHeader title="Change of working style" subtitle="Indications (not proof) of how the way of working changed between the two commits" />
      <ul className="space-y-2">
        {signals.map((s) => (
          <li key={s.id} className="flex items-start gap-3 text-small">
            <Badge tone={s.direction === "better" ? "success" : s.direction === "worse" ? "danger" : "neutral"}>{s.direction ?? "neutral"}</Badge>
            <span className="min-w-0 flex-1">
              <span className="font-semibold text-fg">{s.label}</span>
              {s.before !== null || s.after !== null ? (
                <span className="ml-2 tabular-nums text-fg-secondary">
                  {formatNumber(s.before, 2)} → {formatNumber(s.after, 2)}
                </span>
              ) : null}
              <span className="block text-caption text-fg-secondary">{s.evidence}</span>
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}
