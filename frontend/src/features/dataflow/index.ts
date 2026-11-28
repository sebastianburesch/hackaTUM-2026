/** FE-14 · Datenfluss (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-14. */
import { Workflow } from "lucide-react";
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-14",
  name: "dataflow",
  nav: { key: "dataflow", labelKey: "common:nav.dataflow", icon: Workflow, order: 40, to: "dataflow" },
  routes: [{ path: "dataflow", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
