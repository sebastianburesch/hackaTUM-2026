/** FE-11 · Methodik (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-11. */
import { BookOpen } from "lucide-react";
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-11",
  name: "methodology",
  nav: { key: "methodology", labelKey: "common:nav.methodology", icon: BookOpen, order: 130, to: "methodology" },
  routes: [{ path: "methodology", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
