/** FE-08 · Verlauf & Drift (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-08. */
import { LineChart } from "lucide-react";
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-08",
  name: "timeline",
  nav: { key: "timeline", labelKey: "common:nav.timeline", icon: LineChart, order: 90, to: "timeline" },
  routes: [{ path: "timeline", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
