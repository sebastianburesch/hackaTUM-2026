/**
 * Application shell: sidebar, top bar, page outlet and the single-instance drawer slots. For routes below
 * `/projects/:pid/a/:aid` it loads the analysis once and provides `AnalysisContext` plus the metric catalogue
 * (names and definitions of the scored metrics, for every "Why?" popover).
 */
import { Suspense, useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Outlet, useParams } from "react-router";

import { useAnalysis, useOverview, useProject } from "../../lib/queries";
import { useDrawerState } from "../../lib/url-state";
import { DrawerShell, LoadingState, MetricCatalogContext, type MetricDef } from "../../ui";
import { AnalysisContext, useBuiltAnalysisCtx } from "../analysis-context";
import type { AnalysisCtx } from "../contracts";
import { registry } from "../features";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";

function useMetricCatalog(ctx: AnalysisCtx | null): Record<string, MetricDef> {
  const ready = Boolean(ctx && ctx.analysis.status === "succeeded");
  const { data } = useOverview(ready ? ctx?.analysisId : undefined);
  return useMemo(() => {
    const catalog: Record<string, MetricDef> = {};
    for (const dim of data?.dimensions ?? []) {
      for (const m of dim.metrics ?? []) {
        catalog[m.metricId] = {
          id: m.metricId,
          module: "",
          name: m.name,
          oneLiner: m.oneLiner ?? "",
          definition: m.definition ?? "",
          unit: m.unit ?? null,
          direction: m.direction ?? "neutral",
          levels: [],
        } as unknown as MetricDef;
      }
    }
    return catalog;
  }, [data]);
}

function DrawerHost({ ctx }: { ctx: AnalysisCtx }) {
  const { t } = useTranslation();
  const drawer = useDrawerState();
  const { findingDrawer: FindingDrawer, entityDrawer: EntityDrawer } = registry.slots;
  const open = Boolean((drawer.finding && FindingDrawer) || (drawer.entity && EntityDrawer));
  if (ctx.analysis.status !== "succeeded") return null;
  return (
    <DrawerShell open={open} onClose={drawer.close} title={drawer.finding ? t("drawer.finding") : t("drawer.entity")}>
      <Suspense fallback={<LoadingState />}>
        {drawer.finding && FindingDrawer ? <FindingDrawer fingerprint={drawer.finding} analysisId={ctx.analysisId} sections={registry.drawerSections} /> : null}
        {!drawer.finding && drawer.entity && EntityDrawer ? <EntityDrawer entityId={drawer.entity} analysisId={ctx.analysisId} sections={registry.entitySections} /> : null}
      </Suspense>
    </DrawerShell>
  );
}

export function AppShell() {
  const { pid, aid } = useParams();
  const analysis = useAnalysis(aid);
  const project = useProject(aid ? pid : undefined);
  const ctx = useBuiltAnalysisCtx(pid, analysis.data, project.data);
  const catalog = useMetricCatalog(ctx);

  return (
    <AnalysisContext.Provider value={ctx}>
      <MetricCatalogContext.Provider value={catalog}>
        <div className="min-h-screen lg:flex">
          <Sidebar />
          <div className="min-w-0 flex-1">
            <Topbar />
            <main className="mx-auto max-w-[1440px] space-y-6 px-4 py-6 pb-24 sm:px-8 sm:py-8">
              <Outlet />
            </main>
          </div>
        </div>
        {ctx ? <DrawerHost ctx={ctx} /> : null}
      </MetricCatalogContext.Provider>
    </AnalysisContext.Provider>
  );
}
