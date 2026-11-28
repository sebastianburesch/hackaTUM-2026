import { ChevronRight } from "lucide-react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useAnalysisCtx } from "../../app/analysis-context";
import { formatDate, formatPercent } from "../../lib/format";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Badge, Card, CardHeader, EmptyState, ErrorState, LoadingState, PageHeader, SegmentedControl, TimeSeriesChart, Toggle, type TimeSeries } from "../../ui";
import { hiddenCoupling, NEXT_LEVEL, useFileGraph, useFindingsIndex, useGraph, useLayers, useStyle, type Level, type StyleView } from "./api";
import { GraphCanvas, type Overlay } from "./GraphCanvas";
import { LayersPanel } from "./Panels";

type ViewMode = "graph" | "layers";
type OverlayKind = "none" | "size" | "findings";
const LEVELS: Level[] = ["module", "dir", "file"];

/** `/architecture?level=&scope=&view=graph|layers&focus=…` (FE-03). */
export default function ArchitecturePage() {
  const { t } = useTranslation("architecture");
  const ctx = useAnalysisCtx();
  const [state, set] = useUrlState(["view", "level", "scope", "problems", "hidden", "overlay", "focus", "repo"] as const);
  const view: ViewMode = state.view === "layers" ? "layers" : "graph";
  // The module graph of a single repo is `view.graph.module.repo:`; system analyses (and some runs) only have
  // `repo:<key>` scopes – fall back to the first module graph that exists instead of showing nothing.
  const moduleScopes = ctx.views.filter((k) => k.startsWith("view.graph.module.")).map((k) => k.slice("view.graph.module.".length));
  const defaultScope = moduleScopes.includes("repo:") || !moduleScopes.length ? "repo:" : (moduleScopes[0] ?? "repo:");
  const rootScope = ctx.kind === "system" && state.repo ? `repo:${state.repo}` : defaultScope;
  const level = (state.level as Level | null) ?? "module";
  const scope = state.scope ?? rootScope;

  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      <StyleBanner analysisId={ctx.analysisId} />
      <StyleHistory analysisId={ctx.analysisId} />
      <SegmentedControl<ViewMode>
        label={t("viewLabel")}
        value={view}
        onChange={(v) => set({ view: v === "graph" ? null : v })}
        options={(["graph", "layers"] as const).map((v) => ({ value: v, label: t(`view.${v}`) }))}
      />
      {view === "graph" ? (
        <GraphSection
          analysisId={ctx.analysisId}
          level={level}
          scope={scope}
          rootScope={rootScope}
          problemsOnly={state.problems === "1"}
          showHidden={state.hidden === "1"}
          overlayKind={(state.overlay as OverlayKind | null) ?? "none"}
          focus={state.focus}
          set={set}
        />
      ) : null}
      {view === "layers" ? <LayersView analysisId={ctx.analysisId} /> : null}
    </div>
  );
}

function StyleBanner({ analysisId }: { analysisId: string }) {
  const { t } = useTranslation("architecture");
  const style = useStyle(analysisId);
  const banner = style.data?.banner;
  if (!banner) return null;
  const alternatives = (banner.alternatives as unknown as [string, number][]).filter(([s]) => s !== banner.style);
  return (
    <Card className="flex flex-wrap items-center gap-3">
      <p className="text-body text-fg">
        {t("style.detected")} <strong>{t(`style.name.${banner.style}`, { defaultValue: banner.style })}</strong> ({t("style.confidence", { value: formatPercent(banner.confidence) })})
      </p>
      {alternatives.length ? (
        <span className="text-small text-fg-secondary">
          {t("style.alternatives")} {alternatives.map(([s, fit]) => `${t(`style.name.${s}`, { defaultValue: s })} ${formatPercent(fit)}`).join(", ")}
        </span>
      ) : null}
      <details className="text-small">
        <summary className="cursor-pointer text-link">{t("common:why.title")}</summary>
        <p className="mt-1 text-fg-secondary">{banner.why}</p>
        {style.data?.explicitConfigs.length ? <p className="mt-1 text-caption text-fg-secondary">{t("style.configs", { files: style.data.explicitConfigs.join(", ") })}</p> : null}
      </details>
    </Card>
  );
}

type StylePoint = StyleView["history"][number];

/** Confidence of the best-matching architecture template per snapshot; one line per template so a change is visible. */
function StyleHistory({ analysisId }: { analysisId: string }) {
  const { t } = useTranslation("architecture");
  const style = useStyle(analysisId);
  const history: StylePoint[] = style.data?.history ?? [];
  if (history.length < 2) return null;
  const name = (s: string) => t(`style.name.${s}`, { defaultValue: s });
  const styles = [...new Set(history.map((p) => p.style))];
  const series: TimeSeries[] = styles.map((s) => ({
    name: name(s),
    points: history.map((p, i) => {
      // keep the line connected across a switch: the point before a change belongs to both templates
      const next = history[i + 1];
      const own = p.style === s || (next !== undefined && next.style === s && p.style !== s);
      return { date: p.date, value: own ? Math.round(p.confidence * 1000) / 10 : null };
    }),
  }));
  const changes = history.flatMap((p, i) => {
    const prev = history[i - 1];
    return prev && prev.style !== p.style ? [`${formatDate(p.date)}: ${name(prev.style)} → ${name(p.style)}`] : [];
  });
  return (
    <TimeSeriesChart
      title="Best-matching architecture over time"
      subtitle={changes.length ? `The most confident template changed ${changes.length}× – ${changes.join(" · ")}` : `The most confident template stayed ${name(history[history.length - 1]?.style ?? "")} across all analysed snapshots`}
      series={series}
      unit="%"
      yMin={0}
      yMax={100}
      height={240}
    />
  );
}

function GraphSection({
  analysisId,
  level,
  scope,
  rootScope,
  problemsOnly,
  showHidden,
  overlayKind,
  focus,
  set,
}: {
  analysisId: string;
  level: Level;
  scope: string;
  rootScope: string;
  problemsOnly: boolean;
  showHidden: boolean;
  overlayKind: OverlayKind;
  focus: string | null;
  set: ReturnType<typeof useUrlState>[1];
}) {
  const { t } = useTranslation("architecture");
  const drawer = useDrawerState();
  const graph = useGraph(analysisId, level, scope);
  const fileGraph = useFileGraph(analysisId);
  const index = useFindingsIndex(analysisId);
  const focusSet = useMemo(() => new Set([...(focus ? focus.split(",") : []), ...(drawer.entity ? [drawer.entity] : [])]), [focus, drawer.entity]);
  const hidden = useMemo(() => (showHidden && level === "module" ? hiddenCoupling(fileGraph.data) : []), [showHidden, level, fileGraph.data]);
  const findingCounts = useMemo(() => new Map((index.data?.modules ?? []).map((m) => [m.value, m.count])), [index.data]);

  const overlay: Overlay | null = useMemo(() => {
    if (overlayKind === "none" || !graph.data) return null;
    const values = new Map(graph.data.nodes.map((n) => [n.id, overlayKind === "size" ? n.size : (findingCounts.get(n.id) ?? 0)]));
    return { values, max: Math.max(1, ...values.values()) };
  }, [overlayKind, graph.data, findingCounts]);

  const crumbs = [{ label: t("crumb.repo"), level: "module" as Level, scope: rootScope }, ...(graph.data?.breadcrumb ?? []).map((id, i) => ({ label: id.replace(/^[a-z]+:/, ""), level: LEVELS[i + 1] ?? "file", scope: id }))];

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1fr_280px]">
      <Card className="min-w-0 space-y-3">
        <nav aria-label={t("crumb.label")} className="flex flex-wrap items-center gap-1 text-small">
          {crumbs.map((c, i) => (
            <span key={`${c.level}:${c.scope}`} className="inline-flex items-center gap-1">
              {i > 0 ? <ChevronRight aria-hidden className="size-3.5 text-fg-secondary" /> : null}
              {i === crumbs.length - 1 ? (
                <span className="font-semibold text-fg">{c.label}</span>
              ) : (
                <button type="button" className="text-link hover:underline" onClick={() => set({ level: c.level === "module" ? null : c.level, scope: c.scope === rootScope ? null : c.scope })}>
                  {c.label}
                </button>
              )}
            </span>
          ))}
        </nav>
        <div className="flex flex-wrap items-center gap-4">
          <Toggle pressed={problemsOnly} onChange={(v) => set({ problems: v ? "1" : null }, { replace: true })} label={t("graph.problemsOnly")} />
          {level === "module" ? <Toggle pressed={showHidden} onChange={(v) => set({ hidden: v ? "1" : null }, { replace: true })} label={t("graph.hidden")} /> : null}
          <label className="inline-flex items-center gap-2 text-small text-fg">
            {t("graph.overlay")}
            <select value={overlayKind} onChange={(e) => set({ overlay: e.target.value === "none" ? null : e.target.value }, { replace: true })} className="h-8 rounded-sm border border-border bg-surface px-2">
              {(["none", "size", "findings"] as const).map((o) => (
                <option key={o} value={o}>
                  {t(`graph.overlayKind.${o}`)}
                </option>
              ))}
            </select>
          </label>
          {focusSet.size && focus ? (
            <button type="button" onClick={() => set({ focus: null }, { replace: true })} className="text-small text-link hover:underline">
              {t("graph.clearFocus")}
            </button>
          ) : null}
        </div>
        {graph.isLoading ? <LoadingState rows={3} /> : null}
        {graph.error ? <EmptyState title={t("graph.noLevel")} body={t("graph.noLevelBody")} /> : null}
        {graph.data ? (
          <GraphCanvas
            graph={graph.data}
            problemsOnly={problemsOnly}
            hidden={hidden}
            overlay={overlay}
            focus={focusSet}
            selected={drawer.entity}
            onSelect={(n) => drawer.openEntity(n.id)}
            onDrill={(n) => {
              const next = NEXT_LEVEL[graph.data?.level ?? level];
              if (next) set({ level: next, scope: n.id, focus: null });
            }}
          />
        ) : null}
        <p className="text-caption text-fg-secondary">{t("graph.whatDoISee")}</p>
        {showHidden && level === "module" && !hidden.length ? <p className="text-caption text-fg-secondary">{t("graph.noHidden")}</p> : null}
      </Card>
      <Card className="h-fit">
        <CardHeader title={t(`list.${graph.data?.level ?? level}`, { defaultValue: t("list.module") })} />
        <ul className="max-h-[560px] space-y-1 overflow-y-auto">
          {[...(graph.data?.nodes ?? [])]
            .sort((a, b) => (findingCounts.get(b.id) ?? 0) - (findingCounts.get(a.id) ?? 0) || b.size - a.size)
            .map((n) => (
              <li key={n.id} className={`flex items-center gap-2 rounded-sm px-2 py-1 text-small ${drawer.entity === n.id ? "bg-surface-subtle" : ""}`}>
                <button type="button" onClick={() => drawer.openEntity(n.id)} className="min-w-0 flex-1 truncate text-left text-fg hover:underline" title={n.id}>
                  {n.label}
                </button>
                <span className="text-caption text-fg-secondary tabular-nums">{n.size}</span>
                {findingCounts.get(n.id) ? (
                  <Link to={`../findings?module=${encodeURIComponent(n.id)}`} relative="path">
                    <Badge tone="warning">{t("list.findings", { count: findingCounts.get(n.id) })}</Badge>
                  </Link>
                ) : null}
              </li>
            ))}
        </ul>
      </Card>
    </div>
  );
}

function LayersView({ analysisId }: { analysisId: string }) {
  const layers = useLayers(analysisId);
  if (layers.isLoading) return <LoadingState />;
  if (layers.error || !layers.data) return <ErrorState error={layers.error} onRetry={() => void layers.refetch()} />;
  return <LayersPanel layers={layers.data} />;
}
