/** FE-06 · Vulnerabilities: dependency vulnerabilities, secrets, code patterns and configuration. */
import { ShieldAlert } from "lucide-react";
import { lazy } from "react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-06",
  name: "vulnerabilities",
  nav: { key: "vulnerabilities", labelKey: "common:nav.vulnerabilities", icon: ShieldAlert, order: 70, to: "vulnerabilities" },
  routes: [{ path: "vulnerabilities", lazy: async () => ({ Component: (await import("./Page")).default }) }],
  drawerSections: [{ id: "vulnerabilities.advisory", order: 40, appliesTo: (f) => f.ruleId.startsWith("SEC-"), component: lazy(() => import("./DrawerSection")) }],
};
