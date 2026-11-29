import { ChevronRight, Network } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useAnalysisCtx } from "../../app/analysis-context";
import { AnalysisCodeDrawer } from "../../app/code-drawer";
import type { Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { useView } from "../../lib/queries";
import { useUrlState } from "../../lib/url-state";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, LoadingState, PageHeader, type CodeTarget } from "../../ui";

type Dataflow = Schemas["DataflowView"];
type Flow = Schemas["DataflowEntry"];
type FileGraph = Schemas["CompactFileGraph"];

/** Layer order of "follow the data" (BE-19 `analyze.dataflow`). */
export const LAYERS = ["entity", "repository", "service", "resource", "client", "ui"] as const;

/** Modules touched by a flow (for "show on module map"). */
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
  const [code, setCode] = useState<CodeTarget | null>(null);
  const layers = LAYERS.filter((l) => flow.layers[l]?.length);
  const extra = Object.keys(flow.layers).filter((l) => !(LAYERS as readonly string[]).includes(l));
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader
          title={flow.entityName}
          subtitle={`${flow.reach} files · ${flow.endpoints.length} endpoints`}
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
                        onClick={() => setCode({ path })}
                        title={path}
                        className="flex w-full items-center gap-1 truncate rounded-xs px-1 text-left font-mono text-caption text-link transition-colors hover:bg-chip"
                      >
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
      <Card>
        <CardHeader title={t("endpoints", { count: flow.endpoints.length })} subtitle="Click an endpoint to see the code that implements it" />
        {flow.endpoints.length ? (
          <ul className="space-y-1 text-small">
            {flow.endpoints.map((e) => (
              <li key={e.id}>
                <button
                  type="button"
                  disabled={!e.span}
                  onClick={() => e.span && setCode({ path: e.span.path, repo: e.span.repo, start: e.span.startLine, end: e.span.endLine, title: `${e.method} ${e.route}` })}
                  className="flex w-full items-center gap-2 rounded-sm px-1 py-0.5 text-left hover:bg-surface-subtle disabled:cursor-default"
                >
                  <Badge>{e.method}</Badge>
                  <code className="min-w-0 flex-1 truncate font-mono text-caption text-link">{e.route}</code>
                  {e.span ? <span className="text-caption text-fg-secondary">{e.span.path.split("/").slice(-1)[0]}:{e.span.startLine}</span> : null}
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-small text-fg-secondary">{t("none")}</p>
        )}
      </Card>
      <AnalysisCodeDrawer target={code} onClose={() => setCode(null)} />
    </div>
  );
}
