/** FE-13 · Suche (Steckbrief: Abschnitt 29). Owned by FE-13.
 * Command palette (`⌘K`) plus the global commands named in the profile. */
import { lazy } from "react";

import type { FeatureModule } from "../../app/contracts";

export const feature: FeatureModule = {
  id: "fe-13",
  name: "search",
  slots: { commandPalette: lazy(() => import("./CommandPalette")) },
  commands: [
    {
      id: "search.compare-ai",
      labelKey: "search:cmd.compareAi",
      section: "actions",
      when: (ctx) => ctx !== null,
      run: ({ navigate, analysis }) => analysis && navigate(`/projects/${analysis.projectId}/compare?preset=ai-march-2025`),
    },
    {
      id: "search.export",
      labelKey: "search:cmd.export",
      section: "actions",
      when: (ctx) => ctx !== null,
      run: ({ navigate, analysis }) => analysis && navigate(`/projects/${analysis.projectId}/a/${analysis.analysisId}/methodology#exports`),
    },
    {
      id: "search.robustness",
      labelKey: "search:cmd.robustness",
      section: "actions",
      when: (ctx) => ctx !== null,
      run: ({ navigate, analysis }) => analysis && navigate(`/projects/${analysis.projectId}/a/${analysis.analysisId}/methodology`),
    },
    { id: "search.new-project", labelKey: "search:cmd.newProject", section: "actions", run: ({ navigate }) => navigate("/projects/new") },
  ],
};
