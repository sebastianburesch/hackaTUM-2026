/** FE-01 · Projekte & Lauf – run part (Steckbrief: Abschnitt 29). Owned by FE-01.
 * The backbone ships the minimal SSE progress page (B5); FE-01 builds the 7-stage stepper. */
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-01",
  name: "run",
  globalRoutes: [{ path: "runs/:jobId", lazy: async () => ({ Component: (await import("./RunPage")).default }) }],
};
