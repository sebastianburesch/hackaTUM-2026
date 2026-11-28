/**
 * Application shell (Abschnitt 17.3, 28.11): sidebar, top bar, page outlet and the single-instance slots
 * (command palette, finding/entity drawer). For routes below `/projects/:pid/a/:aid` it loads the analysis
 * once and provides `AnalysisContext` plus the metric catalogue (for every "Warum?" popover).
 */
import { Suspense, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Outlet, useParams } from "react-router";

import type { Schemas } from "../../lib/api";
import { useAnalysis, useProject, useView } from "../../lib/queries";
import { useDrawerState } from "../../lib/url-state";
import { DrawerShell, LoadingState, MetricCatalogContext, type MetricDef } from "../../ui";
import { AnalysisContext, useBuiltAnalysisCtx } from "../analysis-context";
import type { AnalysisCtx } from "../contracts";
import { registry } from "../features";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";

type MethodologyView = Schemas["MethodologyView"];

function useMetricCatalog(ctx: AnalysisCtx | null): Record<string, MetricDef> {
  const enabled = Boolean(ctx && ctx.analysis.status === "succeeded" && ctx.views.includes("view.methodology"));
  const { data } = useView<MethodologyView>(ctx?.analysisId, "view.methodology", { enabled });
  return useMemo(() => Object.fromEntries((data?.metrics ?? []).map((m) => [m.id, m])), [data]);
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
  const [paletteOpen, setPaletteOpen] = useState(false);
  const Palette = registry.slots.commandPalette;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <AnalysisContext.Provider value={ctx}>
      <MetricCatalogContext.Provider value={catalog}>
        <div className="min-h-screen lg:flex">
          <Sidebar />
          <div className="min-w-0 flex-1">
            <Topbar onOpenPalette={() => setPaletteOpen(true)} />
            <main className="mx-auto max-w-[1440px] space-y-6 px-4 py-6 pb-24 sm:px-8 sm:py-8">
              <Outlet />
            </main>
          </div>
        </div>
        {Palette && paletteOpen ? (
          <Suspense fallback={null}>
            <Palette open={paletteOpen} onClose={() => setPaletteOpen(false)} commands={registry.commands} />
          </Suspense>
        ) : null}
        {ctx ? <DrawerHost ctx={ctx} /> : null}
      </MetricCatalogContext.Provider>
    </AnalysisContext.Provider>
  );
}
