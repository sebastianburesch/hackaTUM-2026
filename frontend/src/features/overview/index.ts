/** FE-02 · Übersicht (Steckbrief: Abschnitt 29). Owned by FE-02.
 * The backbone ships a minimal overview with real data (B5: "Die Shell zeigt den Skelett-Report über die
 * echte API"); FE-02 builds the full 5-second view, mini map, drift teaser and tour. */
import { LayoutDashboard } from "lucide-react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-02",
  name: "overview",
  nav: { key: "overview", labelKey: "common:nav.overview", icon: LayoutDashboard, order: 10, to: "" },
  routes: [{ index: true, lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
