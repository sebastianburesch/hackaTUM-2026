/** The current analysis for all pages below `/projects/:pid/a/:aid` (provided by the AppShell). */
import { createContext, useContext, useMemo } from "react";

import type { AnalysisOut, ProjectOut } from "../lib/api";
import type { AnalysisCtx } from "./contracts";

export const AnalysisContext = createContext<AnalysisCtx | null>(null);

export function useAnalysisCtx(): AnalysisCtx {
  const value = useContext(AnalysisContext);
  if (!value) throw new Error("useAnalysisCtx must be used below /projects/:pid/a/:aid");
  return value;
}

export function useOptionalAnalysisCtx(): AnalysisCtx | null {
  return useContext(AnalysisContext);
}

/** Repo keys of an analysis: the parts of a system analysis, otherwise its single repo. */
export function repoKeysOf(analysis: AnalysisOut): string[] {
  if (analysis.kind === "system") return (analysis.systemParts ?? []).map((part) => part.repositoryKey);
  return analysis.repoKey ? [analysis.repoKey] : [];
}

export function buildAnalysisCtx(pid: string, analysis: AnalysisOut, project: ProjectOut | undefined): AnalysisCtx {
  return {
    projectId: pid,
    analysisId: analysis.id,
    analysis,
    project,
    kind: analysis.kind === "system" ? "system" : "repo",
    repoKeys: repoKeysOf(analysis),
    views: analysis.views,
  };
}

/** Memoised context value (null until the analysis is loaded). */
export function useBuiltAnalysisCtx(pid: string | undefined, analysis: AnalysisOut | undefined, project: ProjectOut | undefined): AnalysisCtx | null {
  return useMemo(() => (pid && analysis ? buildAnalysisCtx(pid, analysis, project) : null), [pid, analysis, project]);
}
