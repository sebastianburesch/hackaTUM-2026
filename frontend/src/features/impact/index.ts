/** FE-14 · Wirkungsanalyse (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-14.
 * Contributes the "Wirkung" section of the entity drawer for files (client-side on `view.filegraph`). */
import { lazy } from "react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-14",
  name: "impact",
  entitySections: [{ id: "impact.file", order: 20, appliesTo: (id) => id.startsWith("file:"), component: lazy(() => import("./ImpactSection")) }],
};
