/** FE-15 · Systemsicht (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-15.
 * Only visible for system analyses (kind === "system"). */
import { Network } from "lucide-react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-15",
  name: "system",
  nav: { key: "system", labelKey: "common:nav.system", icon: Network, order: 20, to: "system", when: (ctx) => ctx.kind === "system" },
  routes: [{ path: "system", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
