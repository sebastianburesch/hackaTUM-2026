/**
 * Resolves what the extension shows (EX-04 "Ablauf"): remote URL → project/repo, HEAD → matching analysis (else the
 * newest analysed ancestor), findings, overview, hotspots and plan. Or a local findings.json/SARIF in offline mode.
 */
import * as fs from "node:fs/promises";
import * as path from "node:path";

import type { Api } from "./api";
import * as git from "./git";
import type { EditorFinding } from "./model";
import { fromApiFinding, parseOffline } from "./offline";
import { sameRepo } from "./repoUrl";

interface RepoOut {
  key: string;
  url: string;
}
interface ProjectOut {
  id: string;
  name: string;
  repos: RepoOut[];
}
interface AnalysisSummary {
  id: string;
  kind: string;
  status: string;
  repoKey: string | null;
  commitSha: string | null;
  commitDate: string | null;
}
interface FindingPage {
  items: Parameters<typeof fromApiFinding>[0][];
  ranks: number[];
  nextCursor: string | null;
}

export interface Overview {
  /** Overall score 1–100. */
  score: number | null;
  summary: string;
}

export interface Session {
  root: string;
  offline: boolean;
  projectId: string | null;
  projectName: string | null;
  repoKey: string | null;
  analysisId: string | null;
  analyzedSha: string | null;
  headSha: string | null;
  exactMatch: boolean;
  findings: EditorFinding[];
  overview: Overview | null;
  hotspots: { path: string; score: number }[];
  actions: { title: string; effort: string | null; findings: number }[];
}

export class NoProjectError extends Error {
  constructor(readonly remote: string | null) {
    super(remote ? `Kein RepoScope-Projekt für ${remote}` : "Kein Git-Remote gefunden");
  }
}

export async function loadOffline(root: string, source: string): Promise<Session> {
  const file = path.isAbsolute(source) ? source : path.join(root, source);
  const findings = parseOffline(await fs.readFile(file, "utf8"));
  return { root, offline: true, projectId: null, projectName: path.basename(file), repoKey: null, analysisId: null, analyzedSha: null, headSha: await git.headSha(root), exactMatch: false, findings, overview: null, hotspots: [], actions: [] };
}

export async function loadFromServer(api: Api, root: string): Promise<Session> {
  const remote = await git.remoteUrl(root);
  const head = await git.headSha(root);
  const projects = await api.get<ProjectOut[]>("/projects");
  const match = remote ? projects.flatMap((p) => p.repos.filter((r) => sameRepo(r.url, remote)).map((r) => ({ project: p, repo: r })))[0] : undefined;
  if (!match) throw new NoProjectError(remote);

  const analyses = (await api.get<AnalysisSummary[]>(`/projects/${match.project.id}/analyses`, { repo_key: match.repo.key, kind: "repo" }))
    .filter((a) => a.status === "succeeded" && a.kind === "repo" && a.repoKey === match.repo.key && a.commitSha)
    .sort((a, b) => (b.commitDate ?? "").localeCompare(a.commitDate ?? ""));
  let chosen = analyses.find((a) => a.commitSha === head);
  const exactMatch = Boolean(chosen);
  if (!chosen) {
    for (const a of analyses) {
      if (await git.isAncestor(root, a.commitSha ?? "")) {
        chosen = a;
        break;
      }
    }
  }
  chosen ??= analyses[0];
  const base: Session = { root, offline: false, projectId: match.project.id, projectName: match.project.name, repoKey: match.repo.key, analysisId: chosen?.id ?? null, analyzedSha: chosen?.commitSha ?? null, headSha: head, exactMatch, findings: [], overview: null, hotspots: [], actions: [] };
  if (!chosen) return base;

  const findings: EditorFinding[] = [];
  let cursor: string | null = null;
  do {
    const page: FindingPage = await api.get<FindingPage>(`/analyses/${chosen.id}/findings`, { limit: 500, cursor: cursor ?? undefined });
    page.items.forEach((f, i) => findings.push(fromApiFinding(f, page.ranks[i] ?? null)));
    cursor = page.nextCursor;
  } while (cursor && findings.length < 5000);

  const [overview, hotspots, actions] = await Promise.all([
    api.get<{ overall: { score: number | null }; summary: { text: string } }>(`/analyses/${chosen.id}/views/view.overview`).catch(() => null),
    api.get<{ files: { fileId: string; revisions: number }[] }>(`/analyses/${chosen.id}/views/view.hotspots`).catch(() => null),
    api.get<{ actions: { title: string; effort: string | null; findingFingerprints: string[] }[] }>(`/analyses/${chosen.id}/views/view.actions`).catch(() => null),
  ]);
  return {
    ...base,
    findings,
    overview: overview ? { score: overview.overall.score, summary: overview.summary.text } : null,
    hotspots: [...(hotspots?.files ?? [])]
      .sort((a, b) => b.revisions - a.revisions)
      .slice(0, 10)
      .map((h) => ({ path: h.fileId.replace(/^file:/, ""), score: h.revisions })),
    actions: (actions?.actions ?? []).map((a) => ({ title: a.title, effort: a.effort, findings: a.findingFingerprints.length })),
  };
}
