/** FE-09 · Maßnahmenplan (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-09. */
import { ListChecks } from "lucide-react";
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-09",
  name: "plan",
  nav: { key: "plan", labelKey: "common:nav.plan", icon: ListChecks, order: 100, to: "plan" },
  routes: [{ path: "plan", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
