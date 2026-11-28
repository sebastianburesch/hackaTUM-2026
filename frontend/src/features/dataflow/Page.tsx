import { AlertTriangle, ChevronRight, Network } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { useView } from "../../lib/queries";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, LoadingState, PageHeader } from "../../ui";

type Dataflow = Schemas["DataflowView"];
type Flow = Schemas["DataflowEntry"];
type FileGraph = Schemas["CompactFileGraph"];

/** Layer order of "Folge den Daten" (Abschnitt BE-19 `analyze.dataflow`). */
export const LAYERS = ["entity", "repository", "service", "resource", "client", "ui"] as const;

/** Modules touched by a flow (for "Pfad in der Modulkarte zeigen"). */
export function modulesOfFlow(flow: Flow, fg: FileGraph | undefined): string[] {
  if (!fg) return [];
  const index = new Map(fg.paths.map((p, i) => [p, i]));
  const files = Object.values(flow.layers).flat();
  return [...new Set(files.map((f) => fg.modules[fg.moduleOf[index.get(f) ?? -1] ?? -1]).filter((m): m is string => Boolean(m)))].sort();
}

/** `/dataflow?entity=` (FE-14) [POC: DataFlow.tsx]: follow an entity through the layers to the UI. */
export default function DataflowPage() {
  const { t } = useTranslation("dataflow");
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useView<Dataflow>(ctx.analysisId, "view.dataflow", { retry: false });
  const fg = useView<FileGraph>(ctx.analysisId, "view.filegraph", { retry: false });
  const [{ flow: selectedId }, set] = useUrlState(["flow"] as const);
  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  if (!data.flows.length) return <EmptyState title={t("empty")} body={t("emptyBody")} />;
  const flows = [...data.flows].sort((a, b) => b.reach - a.reach || a.entityName.localeCompare(b.entityName));
  const flow = flows.find((f) => f.entityId === selectedId) ?? flows[0];
  if (!flow) return null;
  const modules = modulesOfFlow(flow, fg.data);

  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[260px_1fr]">
        <Card className="h-fit">
          <CardHeader title={t("entities")} />
          <ul className="space-y-1">
            {flows.map((f) => (
              <li key={f.entityId}>
                <button
                  type="button"
                  aria-pressed={f.entityId === flow.entityId}
                  onClick={() => set({ flow: f.entityId }, { replace: true })}
                  className={cn("flex w-full items-center justify-between rounded-sm px-2 py-1 text-left text-small", f.entityId === flow.entityId ? "bg-surface-subtle font-semibold text-fg" : "text-fg hover:bg-surface-subtle")}
                >
                  <span className="truncate">{f.entityName}</span>
                  <span className="text-caption text-fg-secondary">{t("reach", { count: f.reach })}</span>
                </button>
              </li>
            ))}
          </ul>
        </Card>
        <FlowView flow={flow} modules={modules} />
      </div>
    </div>
  );
}

function FlowView({ flow, modules }: { flow: Flow; modules: string[] }) {
  const { t } = useTranslation("dataflow");
  const ctx = useAnalysisCtx();
  const drawer = useDrawerState();
  const leaks = new Set(flow.leaks);
  const layers = LAYERS.filter((l) => flow.layers[l]?.length);
  const extra = Object.keys(flow.layers).filter((l) => !(LAYERS as readonly string[]).includes(l));
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader
          title={flow.entityName}
          subtitle={t("flowSubtitle", { reach: flow.reach, endpoints: flow.endpoints.length, leaks: flow.leaks.length })}
          actions={
            modules.length ? (
              <Link to={`/projects/${ctx.projectId}/a/${ctx.analysisId}/architecture?focus=${encodeURIComponent(modules.join(","))}`}>
                <Button size="sm">
                  <Network aria-hidden />
                  {t("showOnMap")}
                </Button>
              </Link>
            ) : null
          }
        />
        <ol className="flex gap-2 overflow-x-auto pb-2" aria-label={t("layersLabel")}>
          {[...layers, ...extra].map((layer, i) => (
            <li key={layer} className="flex shrink-0 items-start gap-2">
              {i > 0 ? <ChevronRight aria-hidden className="mt-8 size-4 text-fg-secondary" /> : null}
              <div className="w-52 rounded-md border border-border bg-surface-subtle p-2">
                <p className="mb-1 flex items-center justify-between text-overline uppercase text-fg-secondary">
                  {t(`layer.${layer}`, { defaultValue: layer })}
                  <span>{flow.layers[layer]?.length ?? 0}</span>
                </p>
                <ul className="space-y-0.5">
                  {(flow.layers[layer] ?? []).slice(0, 40).map((path) => (
                    <li key={path}>
                      <button
                        type="button"
                        onClick={() => drawer.openEntity(`file:${path}`)}
                        title={path}
                        className={cn("flex w-full items-center gap-1 truncate rounded-xs px-1 text-left font-mono text-caption hover:underline", leaks.has(path) ? "bg-danger-bg text-danger-text" : "text-link")}
                      >
                        {leaks.has(path) ? <AlertTriangle aria-label={t("leak")} className="size-3 shrink-0" /> : null}
                        <span className="truncate">{path.split("/").slice(-1)[0]}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            </li>
          ))}
        </ol>
        <p className="mt-2 text-caption text-fg-secondary">{t("whatDoISee")}</p>
      </Card>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title={t("endpoints", { count: flow.endpoints.length })} />
          {flow.endpoints.length ? (
            <ul className="space-y-1 text-small">
              {flow.endpoints.map((e) => (
                <li key={e.id} className="flex items-center gap-2">
                  <Badge>{e.method}</Badge>
                  <code className="min-w-0 flex-1 truncate font-mono text-caption text-fg">{e.route}</code>
                  {e.span ? (
                    <button type="button" onClick={() => drawer.openEntity(`file:${e.span?.path ?? ""}`)} className="text-caption text-link hover:underline">
                      {e.span.path.split("/").slice(-1)[0]}:{e.span.startLine}
                    </button>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-small text-fg-secondary">{t("none")}</p>
          )}
        </Card>
        <Card>
          <CardHeader title={t("leaks", { count: flow.leaks.length })} subtitle={t("leaksHint")} />
          {flow.leaks.length ? (
            <ul className="space-y-1">
              {flow.leaks.map((p) => (
                <li key={p}>
                  <button type="button" onClick={() => drawer.openEntity(`file:${p}`)} className="font-mono text-caption text-danger-text hover:underline">
                    {p}
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-small text-fg-secondary">{t("noLeaks")}</p>
          )}
        </Card>
      </div>
    </div>
  );
}
