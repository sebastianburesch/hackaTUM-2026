/** FE-12 · Drawer, Code & IDE – entity drawer (Steckbrief: Abschnitt 29). Owned by FE-12. */
import { lazy } from "react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-12",
  name: "entity-drawer",
  slots: { entityDrawer: lazy(() => import("./EntityDrawer")) },
};
