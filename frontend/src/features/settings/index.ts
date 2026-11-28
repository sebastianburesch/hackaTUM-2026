/** FE-11 · Settings: local clone paths for IDE links and the AI cost overview. Reachable inside a project (the
 * analysis navigation stays visible) and globally from the project list. */
import { Settings } from "lucide-react";

import type { FeatureModule } from "../../app/contracts";

const page = async () => ({ Component: (await import("./Page")).default });

export const feature: FeatureModule = {
  id: "fe-11",
  name: "settings",
  nav: { key: "settings", labelKey: "common:nav.settings", icon: Settings, order: 200, to: "settings", footer: true },
  routes: [{ path: "settings", lazy: page }],
  globalRoutes: [{ path: "settings", lazy: page }],
};
