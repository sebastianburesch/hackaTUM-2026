/** FE-10 · Compare: side-by-side comparison of two analysed commits of this analysis
 * (`/compare?base=<sha>&head=<sha>`). */
import { GitCompare } from "lucide-react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-10",
  name: "compare",
  nav: { key: "compare", labelKey: "common:nav.compare", icon: GitCompare, order: 110, to: "compare", when: (ctx) => ctx.kind === "repo" },
  routes: [{ path: "compare", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
