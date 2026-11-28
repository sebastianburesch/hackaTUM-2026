/** FE-10 · Vergleich (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-10.
 * Project-level route `/projects/:pid/compare?base=&head=` or `?preset=` (Abschnitt 28.2). */
import { GitCompare } from "lucide-react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-10",
  name: "compare",
  nav: { key: "compare", labelKey: "common:nav.compare", icon: GitCompare, order: 120, to: "/projects/:pid/compare", absolute: true },
  globalRoutes: [{ path: "projects/:pid/compare", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
