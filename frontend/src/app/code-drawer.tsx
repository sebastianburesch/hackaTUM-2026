/** Feature-facing wrapper around the CodeDrawer: fills in repository locations, repo keys and the settings link. */
import { useMemo } from "react";

import { CodeDrawer, type CodeTarget, type RepoLocation } from "../ui";
import { useAnalysisCtx } from "./analysis-context";

export function AnalysisCodeDrawer({ target, onClose }: { target: CodeTarget | null; onClose: () => void }) {
  const ctx = useAnalysisCtx();
  const locations = useMemo<Record<string, RepoLocation>>(
    () => Object.fromEntries((ctx.project?.repos ?? []).map((r) => [r.key, { host: r.host, owner: r.owner, repo: r.repo }])),
    [ctx.project],
  );
  return (
    <CodeDrawer
      target={target}
      onClose={onClose}
      analysisId={ctx.analysisId}
      locations={locations}
      repoKeys={ctx.repoKeys}
      projectId={ctx.projectId}
      settingsHref={`/projects/${ctx.projectId}/a/${ctx.analysisId}/settings`}
    />
  );
}
