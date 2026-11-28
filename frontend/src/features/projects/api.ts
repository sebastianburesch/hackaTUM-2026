/** FE-01 server state: project history, create, re-analyse and delete (Abschnitt 16.1). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiGet, apiSend, type Schemas } from "../../lib/api";
import { queryKeys } from "../../lib/queries";

export type AnalysisSummary = Schemas["AnalysisSummaryOut"];
export type AnalysisRequestOut = Schemas["AnalysisRequestOut"];
export type RepoIn = Schemas["RepoIn"];
export type ProjectIn = Schemas["ProjectIn"];

export function useProjectAnalyses(pid: string) {
  return useQuery({ queryKey: ["project-analyses", pid], queryFn: () => apiGet<AnalysisSummary[]>(`/projects/${pid}/analyses`) });
}

/** The job to follow after starting analyses: the system job if there is one, otherwise the first repo job. */
export function runTarget(out: AnalysisRequestOut): string | null {
  return out.systemJobId ?? out.jobIds[0] ?? null;
}

/** Link to the run page; `analyses=job:analysis,…` lets it show live progress before the job has a result. */
export function runUrl(jobId: string, pairs: [string | null | undefined, string | null | undefined][]): string {
  const known = pairs.filter((p): p is [string, string] => Boolean(p[0] && p[1])).map(([j, a]) => `${j}:${a}`);
  return known.length ? `/runs/${jobId}?analyses=${encodeURIComponent(known.join(","))}` : `/runs/${jobId}`;
}

export function runUrlFor(out: AnalysisRequestOut): string | null {
  const job = runTarget(out);
  if (!job) return null;
  const pairs: [string | null, string | null][] = out.jobIds.map((j, i) => [j, out.analysisIds[i] ?? null]);
  pairs.push([out.systemJobId ?? null, out.systemAnalysisId ?? null]);
  return runUrl(job, pairs);
}

export function useStartAnalysis() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (pid: string) => apiSend<AnalysisRequestOut>("POST", `/projects/${pid}/analyses`, {}),
    onSuccess: () => void client.invalidateQueries({ queryKey: queryKeys.projects }),
  });
}

export function useCreateProject() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ body, settings }: { body: ProjectIn; settings: Record<string, unknown> }) => {
      const project = await apiSend<Schemas["ProjectOut"]>("POST", "/projects", body);
      // Options live in `projects.settings`; a failure here must not block the first analysis.
      await apiSend("PATCH", `/projects/${project.id}`, { settings }).catch(() => undefined);
      const run = await apiSend<AnalysisRequestOut>("POST", `/projects/${project.id}/analyses`, {});
      return { project, run };
    },
    onSuccess: () => void client.invalidateQueries({ queryKey: queryKeys.projects }),
  });
}

export function useDeleteProject() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (pid: string) => apiSend<undefined>("DELETE", `/projects/${pid}`),
    onSuccess: () => void client.invalidateQueries({ queryKey: queryKeys.projects }),
  });
}

/** Latest analysis that represents the project: system if present, otherwise the first repo. */
export function headline<T extends { kind: string; status: string }>(analyses: T[]): T | undefined {
  const done = analyses.filter((a) => a.status === "succeeded");
  return done.find((a) => a.kind === "system") ?? done[0];
}
