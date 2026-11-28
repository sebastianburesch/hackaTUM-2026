/**
 * Frontend extension contract (Abschnitt 17.3). Backbone-owned; changes only via CCR.
 *
 * Every feature exports a `FeatureModule` from `src/features/<name>/index.ts`. The shell mounts its routes,
 * navigation entry, palette commands, drawer sections and slots. Features never import other features
 * (ESLint boundaries); shared code lives in `src/ui` and `src/lib`.
 */
import type { LucideIcon } from "lucide-react";
import type { ComponentType, LazyExoticComponent } from "react";
import type { RouteObject } from "react-router";

import type { AnalysisOut, FindingOut, ProjectOut } from "../lib/api";

export interface AnalysisCtx {
  projectId: string;
  analysisId: string;
  analysis: AnalysisOut;
  project: ProjectOut | undefined;
  kind: "repo" | "system";
  repoKeys: string[];
  /** Pre-computed view keys available for this analysis (`view.*`). */
  views: string[];
}

export type LazyComponent<P> = LazyExoticComponent<ComponentType<P>>;

export interface FeatureNav {
  key: string;
  /** i18n key, e.g. `common:nav.architecture`. */
  labelKey: string;
  icon: LucideIcon;
  /** Sort order in the left navigation (Abschnitt 28.11). */
  order: number;
  /** Route below `/projects/:pid/a/:aid` (relative) or absolute path when `absolute` is set.
   * Absolute paths may contain `:pid` / `:aid`; the shell substitutes the current values. */
  to: string;
  absolute?: boolean;
  when?: (ctx: AnalysisCtx) => boolean;
}

export interface PaletteContext {
  navigate: (to: string) => void;
  analysis: AnalysisCtx | null;
}

export interface PaletteCommand {
  id: string;
  labelKey: string;
  section: "views" | "actions";
  shortcut?: string;
  when?: (ctx: AnalysisCtx | null) => boolean;
  run: (ctx: PaletteContext) => void;
}

export interface FindingDetailSection {
  id: string;
  order: number;
  appliesTo: (finding: FindingOut) => boolean;
  component: LazyComponent<{ finding: FindingOut; analysisId: string }>;
}

export interface EntityDetailSection {
  id: string;
  order: number;
  appliesTo: (entityId: string) => boolean;
  component: LazyComponent<{ entityId: string; analysisId: string }>;
}

/** Single-instance UI the shell mounts (provided by exactly one feature). */
export interface FeatureSlots {
  findingDrawer?: LazyComponent<{ fingerprint: string; analysisId: string; sections: FindingDetailSection[] }>;
  entityDrawer?: LazyComponent<{ entityId: string; analysisId: string; sections: EntityDetailSection[] }>;
  commandPalette?: LazyComponent<{ open: boolean; onClose: () => void; commands: PaletteCommand[] }>;
}

export interface FeatureModule {
  /** Module ID from Abschnitt 5.2, e.g. `fe-04`. */
  id: string;
  /** Folder name below `src/features/` (also the i18n namespace). */
  name: string;
  /** Routes relative to `/projects/:pid/a/:aid`. */
  routes?: RouteObject[];
  /** Absolute routes (projects, runs, compare, settings, admin). */
  globalRoutes?: RouteObject[];
  nav?: FeatureNav;
  commands?: PaletteCommand[];
  drawerSections?: FindingDetailSection[];
  entitySections?: EntityDetailSection[];
  slots?: FeatureSlots;
}
