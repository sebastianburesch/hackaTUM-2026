/** FE-09 · Refactoring-Simulator (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-09.
 * Reached from the plan page (`/plan` → `/simulator`); no own nav entry. */
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-09",
  name: "simulator",
  routes: [{ path: "simulator", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
