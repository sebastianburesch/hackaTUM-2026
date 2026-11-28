/** FE-06 · Security (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-06. */
import { ShieldCheck } from "lucide-react";
import { lazy } from "react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-06",
  name: "security",
  nav: { key: "security", labelKey: "common:nav.security", icon: ShieldCheck, order: 70, to: "security" },
  routes: [{ path: "security", lazy: async () => ({ Component: (await import("./Page")).default }) }],
  drawerSections: [{ id: "security.advisory", order: 40, appliesTo: (f) => f.ruleId.startsWith("SEC-"), component: lazy(() => import("./DrawerSection")) }],
};
