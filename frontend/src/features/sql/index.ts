/** FE-16 · SQL-Konsole (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-16. */
import { Database } from "lucide-react";
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-16",
  name: "sql",
  nav: { key: "sql", labelKey: "common:nav.sql", icon: Database, order: 140, to: "sql" },
  routes: [{ path: "sql", lazy: async () => ({ Component: (await import("./Page")).default }) }],
};
