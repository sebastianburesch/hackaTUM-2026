/** FE-13 · Suche (Steckbrief: Abschnitt 29). Owned by FE-13.
 * The backbone ships a minimal palette (search + registered commands); FE-13 replaces it with `cmdk`. */
import { lazy } from "react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-13",
  name: "search",
  slots: { commandPalette: lazy(() => import("./CommandPalette")) },
};
