/** FE-03 server state: architecture views (Abschnitt 14.3) and the drill-down graph. */
import type { Schemas } from "../../lib/api";
import { useView } from "../../lib/queries";

export type Graph = Schemas["GraphView"];
export type GraphNode = Schemas["GraphNode"];
export type GraphEdge = Schemas["GraphViewEdge"];
export type Dsm = Schemas["DsmView"];
export type StyleView = Schemas["ArchitectureStyleView"];
export type LayersView = Schemas["ArchitectureLayersView"];
export type InsightsView = Schemas["ArchitectureInsightsView"];
export type FileGraph = Schemas["CompactFileGraph"];
export type FindingsIndex = Schemas["FindingsIndexView"];

export type Level = "subsystem" | "module" | "dir" | "file";

export const NEXT_LEVEL: Partial<Record<Level, Level>> = { subsystem: "module", module: "dir", dir: "file" };

/** `view.graph.<level>.<scope>`; the repo scope is `repo:` (or `repo:<key>` in system analyses). */
export function graphKey(level: Level, scope: string): string {
  return `view.graph.${level}.${scope}`;
}

export const useGraph = (aid: string, level: Level, scope: string) => useView<Graph>(aid, graphKey(level, scope), { retry: false });
export const useStyle = (aid: string) => useView<StyleView>(aid, "view.architecture.style", { retry: false });
export const useLayers = (aid: string) => useView<LayersView>(aid, "view.architecture.layers", { retry: false });
export const useInsights = (aid: string) => useView<InsightsView>(aid, "view.architecture.insights", { retry: false });
export const useDsm = (aid: string) => useView<Dsm>(aid, "view.dsm.module", { retry: false });
export const useFileGraph = (aid: string) => useView<FileGraph>(aid, "view.filegraph", { retry: false });
export const useFindingsIndex = (aid: string) => useView<FindingsIndex>(aid, "view.findings_index", { retry: false });

/**
 * Hidden coupling (D1) at module level: co-change partners between files of different modules where no import edge
 * connects the two modules. Returns module pairs with the strongest probability.
 */
export function hiddenCoupling(fg: FileGraph | undefined, minProbability = 0.5): { source: string; target: string; probability: number }[] {
  if (!fg?.cochange) return [];
  const imports = new Set(fg.edges.map(([a, b]) => `${fg.moduleOf[a] ?? -1}>${fg.moduleOf[b] ?? -1}`));
  const best = new Map<string, number>();
  for (const [file, partners] of Object.entries(fg.cochange)) {
    const ma = fg.moduleOf[Number(file)];
    if (ma === undefined) continue;
    for (const p of partners) {
      const mb = fg.moduleOf[p.index];
      if (mb === undefined || mb === ma || p.probability < minProbability) continue;
      if (imports.has(`${ma}>${mb}`) || imports.has(`${mb}>${ma}`)) continue;
      const key = ma < mb ? `${ma}|${mb}` : `${mb}|${ma}`;
      best.set(key, Math.max(best.get(key) ?? 0, p.probability));
    }
  }
  return [...best.entries()]
    .map(([key, probability]) => {
      const [a, b] = key.split("|").map(Number);
      return { source: fg.modules[a ?? 0] ?? "", target: fg.modules[b ?? 0] ?? "", probability };
    })
    .sort((x, y) => y.probability - x.probability || x.source.localeCompare(y.source));
}
