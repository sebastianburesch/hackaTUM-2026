/** Erosion forensics (CCR-0142): page "Erosion" and a drawer line for cycle, layer and API-bypass findings. */
import { Waypoints } from "lucide-react";
import { lazy } from "react";

import type { FeatureModule } from "../../app/contracts";
import { EROSION_RULES } from "./api";

export const feature: FeatureModule = {
  id: "fe-17",
  name: "erosion",
  nav: { key: "erosion", labelKey: "erosion:nav", icon: Waypoints, order: 35, to: "erosion", when: (ctx) => ctx.kind === "repo" },
  routes: [{ path: "erosion", lazy: async () => ({ Component: (await import("./Page")).default }) }],
  drawerSections: [{ id: "erosion.boundary", order: 15, appliesTo: (f) => EROSION_RULES.has(f.ruleId), component: lazy(() => import("./DrawerSection")) }],
};
