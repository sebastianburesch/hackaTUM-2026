/**
 * TanStack Query hooks for the backbone endpoints (Abschnitt 28.14: server state only via TanStack Query).
 * Analyses are immutable once succeeded, so their views are cached forever (`staleTime: Infinity`).
 * Features add their own hooks in `features/<x>/api.ts` on top of `apiGet`/`getView`.
 */
import { useQuery, type UseQueryOptions } from "@tanstack/react-query";

import { apiGet, getView, type AnalysisOut, type FindingDetail, type FindingOrigin, type FindingPage, type OverviewView, type ProjectOut } from "./api";

export const queryKeys = {
  projects: ["projects"] as const,
  project: (pid: string) => ["project", pid] as const,
  analysis: (aid: string) => ["analysis", aid] as const,
  view: (aid: string, key: string) => ["view", aid, key] as const,
  findings: (aid: string, params: Record<string, unknown>) => ["findings", aid, params] as const,
  finding: (aid: string, fp: string) => ["finding", aid, fp] as const,
  findingOrigin: (aid: string, fp: string) => ["finding-origin", aid, fp] as const,
};

const immutable = { staleTime: Number.POSITIVE_INFINITY, gcTime: 30 * 60_000 } as const;

export function useProjects() {
  return useQuery({ queryKey: queryKeys.projects, queryFn: () => apiGet<ProjectOut[]>("/projects") });
}

export function useProject(pid: string | undefined) {
  return useQuery({
    queryKey: queryKeys.project(pid ?? ""),
    queryFn: () => apiGet<ProjectOut>(`/projects/${pid}`),
    enabled: Boolean(pid),
  });
}

export function useAnalysis(aid: string | undefined) {
  return useQuery({
    queryKey: queryKeys.analysis(aid ?? ""),
    queryFn: () => apiGet<AnalysisOut>(`/analyses/${aid}`),
    enabled: Boolean(aid),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "queued" || status === "running" ? 3000 : false;
    },
  });
}

export function useView<T>(aid: string | undefined, viewKey: string, options?: Partial<UseQueryOptions<T>>) {
  return useQuery<T>({
    queryKey: queryKeys.view(aid ?? "", viewKey),
    queryFn: () => getView<T>(aid ?? "", viewKey),
    enabled: Boolean(aid),
    ...immutable,
    ...options,
  });
}

export function useOverview(aid: string | undefined) {
  return useView<OverviewView>(aid, "view.overview");
}

export function useFindings(aid: string | undefined, params: Record<string, string | number | boolean | undefined> = {}) {
  return useQuery({
    queryKey: queryKeys.findings(aid ?? "", params),
    queryFn: () => apiGet<FindingPage>(`/analyses/${aid}/findings`, params),
    enabled: Boolean(aid),
    ...immutable,
  });
}

export function useFinding(aid: string | undefined, fingerprint: string | null) {
  return useQuery({
    queryKey: queryKeys.finding(aid ?? "", fingerprint ?? ""),
    queryFn: () => apiGet<FindingDetail>(`/analyses/${aid}/findings/${fingerprint}`),
    enabled: Boolean(aid && fingerprint),
    ...immutable,
  });
}

/** Birth certificate of a finding (computed on request by the backend, CCR-0141); its own query so the drawer never waits for it. */
export function useFindingOrigin(aid: string | undefined, fingerprint: string | null) {
  return useQuery({
    queryKey: queryKeys.findingOrigin(aid ?? "", fingerprint ?? ""),
    queryFn: () => apiGet<FindingOrigin>(`/analyses/${aid}/findings/${fingerprint}/origin`),
    enabled: Boolean(aid && fingerprint),
    retry: false,
    ...immutable,
  });
}
