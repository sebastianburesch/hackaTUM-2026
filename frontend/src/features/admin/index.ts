/** FE-11 · Methodik & Admin – admin part (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-11. */
import { Coins } from "lucide-react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-11",
  name: "admin",
  nav: { key: "admin", labelKey: "common:nav.admin", icon: Coins, order: 210, to: "/admin/llm", absolute: true },
  globalRoutes: [{ path: "admin/llm", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
