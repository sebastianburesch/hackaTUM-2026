/** FE-01 · Projekte & Lauf – projects part (Steckbrief: Abschnitt 29). Owned by FE-01.
 * The backbone ships a minimal project list so the shell is navigable; FE-01 builds the full level 0. */
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-01",
  name: "projects",
  globalRoutes: [
    { index: true, lazy: async () => ({ Component: (await import("./ProjectsPage")).default }) },
    { path: "projects/new", lazy: async () => ({ Component: (await import("./NewProjectPage")).default }) },
  ],
};
