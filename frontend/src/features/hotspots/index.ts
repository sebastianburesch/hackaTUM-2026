/** FE-04 · Hotspots (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-04. */
import { Flame } from "lucide-react";
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-04",
  name: "hotspots",
  nav: { key: "hotspots", labelKey: "common:nav.hotspots", icon: Flame, order: 50, to: "hotspots" },
  routes: [{ path: "hotspots", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
