/** FE-07 · Team & Pflege (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-07. */
import { Users } from "lucide-react";
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-07",
  name: "team",
  nav: { key: "team", labelKey: "common:nav.team", icon: Users, order: 80, to: "team" },
  routes: [{ path: "team", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
