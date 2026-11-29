/**
 * IDE deep links. The local clone path per repository is set per project in the project settings and stored in
 * localStorage under `IDE_STORAGE_KEY` (`projects[projectId][repoKey]`). `paths` is the older, project-independent
 * map and only used as a fallback.
 */
export const IDE_STORAGE_KEY = "repomonitor.ide.v1";

export type IdeId = "vscode" | "cursor" | "idea";
export const IDES: IdeId[] = ["vscode", "cursor", "idea"];

export interface IdeSettings {
  /** Legacy, project-independent clone path per repository key ("" = the repository of a single-repo analysis). */
  paths: Record<string, string>;
  /** Clone path per project and repository key. */
  projects?: Record<string, Record<string, string>>;
}

export function readIdeSettings(): IdeSettings {
  try {
    const raw = localStorage.getItem(IDE_STORAGE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Partial<IdeSettings>) : {};
    return { paths: parsed.paths ?? {}, projects: parsed.projects ?? {} };
  } catch {
    return { paths: {} };
  }
}

function lookup(paths: Record<string, string> | undefined, repoKey: string, repoKeys: string[]): string | null {
  if (!paths) return null;
  const direct = paths[repoKey];
  if (direct) return direct;
  if (repoKey === "" && repoKeys.length === 1) return paths[repoKeys[0] ?? ""] || null;
  return null;
}

/** Clone path for a span: the project's folder for the repo first, then the legacy project-independent one. */
export function clonePath(settings: IdeSettings, repoKey: string, repoKeys: string[], projectId?: string | null): string | null {
  return (projectId ? lookup(settings.projects?.[projectId], repoKey, repoKeys) : null) ?? lookup(settings.paths, repoKey, repoKeys);
}

/** The clone paths configured for one project (legacy paths of its repos as the starting point). */
export function projectPaths(settings: IdeSettings, projectId: string, repoKeys: string[]): Record<string, string> {
  const own = settings.projects?.[projectId];
  if (own) return { ...own };
  return Object.fromEntries(repoKeys.flatMap((k) => (settings.paths[k] ? [[k, settings.paths[k]]] : [])));
}

export function writeProjectPaths(projectId: string, paths: Record<string, string>): void {
  const current = readIdeSettings();
  const clean = Object.fromEntries(
    Object.entries(paths)
      .filter(([, v]) => v.trim())
      .map(([k, v]) => [k, v.trim()]),
  );
  writeIdeSettings({ ...current, projects: { ...(current.projects ?? {}), [projectId]: clean } });
}

export function ideUrl(ide: IdeId, root: string, path: string, line: number): string {
  const file = `${root.replace(/[\\/]+$/, "").replace(/\\/g, "/")}/${path}`;
  if (ide === "idea") return `idea://open?file=${encodeURIComponent(file)}&line=${line}`;
  const prefix = file.startsWith("/") ? "" : "/";
  return `${ide}://file${prefix}${encodeURI(file)}:${line}:1`;
}

export function writeIdeSettings(settings: IdeSettings): void {
  localStorage.setItem(IDE_STORAGE_KEY, JSON.stringify(settings));
}
