/** FE-17 · Dependencies: inventory, outdated share and mean major-version lag. */
import { Package } from "lucide-react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-17",
  name: "dependencies",
  nav: { key: "dependencies", labelKey: "common:nav.dependencies", icon: Package, order: 85, to: "dependencies" },
  routes: [{ path: "dependencies", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
