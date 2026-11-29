/** FE-03 · Architektur (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-03. */
import { Boxes } from "lucide-react";
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-03",
  name: "architecture",
  nav: { key: "architecture", labelKey: "common:nav.architecture", icon: Boxes, order: 30, to: "architecture" },
  routes: [{ path: "architecture", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
