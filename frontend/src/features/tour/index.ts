/** FE-02 · Geführte Tour (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 29). Owned by FE-02.
 * The tour itself renders on the overview (`features/overview/Tour.tsx`); this feature contributes the palette
 * command that restarts it via `?tour=1`. */
import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-02",
  name: "tour",
  commands: [
    {
      id: "tour.start",
      labelKey: "tour:start",
      section: "actions",
      when: (ctx) => ctx !== null,
      run: ({ navigate, analysis }) => {
        if (analysis) navigate(`/projects/${analysis.projectId}/a/${analysis.analysisId}?tour=1`);
      },
    },
  ],
};
