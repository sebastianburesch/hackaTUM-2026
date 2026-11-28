/** FE-12 · Drawer, Code & IDE – IDE settings (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-12. */
import { Settings } from "lucide-react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-12",
  name: "ide",
  nav: { key: "settings", labelKey: "common:nav.settings", icon: Settings, order: 200, to: "/settings", absolute: true },
  globalRoutes: [{ path: "settings", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
