/** FE-12 · Drawer, Code & IDE – finding drawer and findings list (Steckbrief: Abschnitt 29). Owned by FE-12.
 * The backbone ships a minimal drawer (facts, code, permalink) to prove traceability end to end. */
import { ListTree } from "lucide-react";
import { lazy } from "react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-12",
  name: "finding-drawer",
  nav: { key: "findings", labelKey: "common:nav.findings", icon: ListTree, order: 100, to: "findings" },
  routes: [{ path: "findings", lazy: async () => ({ Component: (await import("./FindingsPage")).default }) }],
  slots: { findingDrawer: lazy(() => import("./FindingDrawer")) },
};
