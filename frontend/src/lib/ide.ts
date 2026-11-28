/**
 * IDE deep links (FE-12) [POC: lib/ide.ts]. The local clone path per repository is entered once in `/settings`
 * (feature `ide`) and stored in localStorage under `IDE_STORAGE_KEY`; features may not import each other, so the
 * key and shape are duplicated in `features/ide/storage.ts` on purpose – keep them in sync.
 */
export const IDE_STORAGE_KEY = "reposcope.ide.v1";

export type IdeId = "vscode" | "cursor" | "idea";
export const IDES: IdeId[] = ["vscode", "cursor", "idea"];

export interface IdeSettings {
  /** Local clone path per repository key ("" = the repository of a single-repo analysis). */
  paths: Record<string, string>;
}

export function readIdeSettings(): IdeSettings {
  try {
    const raw = localStorage.getItem(IDE_STORAGE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Partial<IdeSettings>) : {};
    return { paths: parsed.paths ?? {} };
  } catch {
    return { paths: {} };
  }
}

/** Resolve the clone path for a span: exact repo key, then the single configured path as a fallback. */
export function clonePath(settings: IdeSettings, repoKey: string, repoKeys: string[]): string | null {
  const direct = settings.paths[repoKey];
  if (direct) return direct;
  if (repoKey === "" && repoKeys.length === 1) return settings.paths[repoKeys[0] ?? ""] ?? null;
  return null;
}

export function ideUrl(ide: IdeId, root: string, path: string, line: number): string {
  const file = `${root.replace(/[\\/]+$/, "").replace(/\\/g, "/")}/${path}`;
  if (ide === "idea") return `idea://open?file=${encodeURIComponent(file)}&line=${line}`;
  const prefix = file.startsWith("/") ? "" : "/";
  return `${ide}://file${prefix}${encodeURI(file)}:${line}:1`;
}
