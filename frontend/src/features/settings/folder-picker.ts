/**
 * Local folder picker for the IDE clone paths. Browsers never reveal a folder's absolute path, only its name
 * (File System Access API, or `webkitdirectory` as a fallback). The absolute path is therefore built from a parent
 * folder that is entered once and remembered in localStorage. When the picked folder is a Git repository, its
 * `origin` remote is read from `.git/config` so the settings can confirm it matches the analysed repository.
 */
export const BASE_STORAGE_KEY = "repomonitor.ide.base.v1";

export interface PickedFolder {
  name: string;
  /** `null`: no `.git` folder found (or not readable through the fallback picker). */
  remote: string | null;
  isGit: boolean;
}

type DirHandle = {
  name: string;
  getDirectoryHandle(name: string): Promise<DirHandle>;
  getFileHandle(name: string): Promise<{ getFile(): Promise<File> }>;
};
type PickerWindow = Window & { showDirectoryPicker?: (options?: { mode?: "read"; id?: string }) => Promise<DirHandle> };

export function readBase(): string {
  try {
    return localStorage.getItem(BASE_STORAGE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function writeBase(base: string): void {
  try {
    if (base.trim()) localStorage.setItem(BASE_STORAGE_KEY, base.trim());
    else localStorage.removeItem(BASE_STORAGE_KEY);
  } catch {
    /* storage unavailable: the base is simply not remembered */
  }
}

const separator = (path: string) => (path.includes("\\") || /^[a-zA-Z]:/.test(path) ? "\\" : "/");

/** `true` for an absolute path (`C:\…`, `\\server\…`, `/…`, `~/…`). */
export function isAbsolute(path: string): boolean {
  return /^([a-zA-Z]:[\\/]|\\\\|\/|~\/)/.test(path.trim());
}

export function joinPath(base: string, name: string): string {
  const root = base.trim().replace(/[\\/]+$/, "");
  return root ? `${root}${separator(root)}${name}` : name;
}

/** Parent folder of an absolute path, `null` for a bare folder name. */
export function parentOf(path: string): string | null {
  const text = path.trim().replace(/[\\/]+$/, "");
  if (!isAbsolute(text)) return null;
  const index = Math.max(text.lastIndexOf("/"), text.lastIndexOf("\\"));
  return index > 0 ? text.slice(0, index) : null;
}

/** URL of `[remote "origin"]` (else the first remote) from the text of a `.git/config`. */
export function originUrl(config: string): string | null {
  let current: string | null = null;
  const urls = new Map<string, string>();
  for (const raw of config.split(/\r?\n/)) {
    const line = raw.trim();
    const section = /^\[remote\s+"([^"]+)"\]$/.exec(line);
    if (section) {
      current = section[1] ?? null;
      continue;
    }
    if (line.startsWith("[")) current = null;
    const url = /^url\s*=\s*(.+)$/.exec(line);
    if (current && url?.[1] && !urls.has(current)) urls.set(current, url[1].trim());
  }
  return urls.get("origin") ?? urls.values().next().value ?? null;
}

/** `owner/repo` of an https, ssh or scp-style Git URL, lower case and without `.git`. */
export function repoSlug(url: string | null | undefined): string | null {
  if (!url) return null;
  const match = /[/:]([^/:]+)\/([^/]+?)(?:\.git)?\/?$/.exec(url.trim());
  return match ? `${match[1]}/${match[2]}`.toLowerCase() : null;
}

export const pickerSupported = () => typeof window !== "undefined" && typeof (window as PickerWindow).showDirectoryPicker === "function";

/** Opens the system folder dialog. Resolves `null` when the user cancels. */
export async function pickFolder(): Promise<PickedFolder | null> {
  const picker = (window as PickerWindow).showDirectoryPicker;
  if (picker) {
    let handle: DirHandle;
    try {
      handle = await picker.call(window, { mode: "read", id: "repomonitor-clone" });
    } catch {
      return null; // AbortError: dialog cancelled
    }
    try {
      const git = await handle.getDirectoryHandle(".git");
      const config = await (await git.getFileHandle("config")).getFile();
      return { name: handle.name, remote: originUrl(await config.text()), isGit: true };
    } catch {
      return { name: handle.name, remote: null, isGit: false };
    }
  }
  return pickWithInput();
}

/** Fallback for browsers without `showDirectoryPicker` (Firefox, Safari): only the folder name is available. */
function pickWithInput(): Promise<PickedFolder | null> {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.setAttribute("webkitdirectory", "");
    input.addEventListener("change", () => {
      const first = input.files?.[0] as (File & { webkitRelativePath?: string }) | undefined;
      const name = first?.webkitRelativePath?.split("/")[0];
      resolve(name ? { name, remote: null, isGit: false } : null);
    });
    input.addEventListener("cancel", () => resolve(null));
    input.click();
  });
}
