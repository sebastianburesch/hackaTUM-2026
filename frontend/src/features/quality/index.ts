/** FE-05 · Qualität (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-05. */
import { Gauge } from "lucide-react";
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-05",
  name: "quality",
  nav: { key: "quality", labelKey: "common:nav.quality", icon: Gauge, order: 60, to: "quality" },
  routes: [{ path: "quality", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
