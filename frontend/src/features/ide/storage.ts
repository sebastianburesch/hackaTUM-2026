/** Local IDE settings – same key and shape as `features/finding-drawer/ide-links.ts` (features may not import each other). */
export const IDE_STORAGE_KEY = "reposcope.ide.v1";

export interface IdeSettings {
  paths: Record<string, string>;
}

export function readSettings(): IdeSettings {
  try {
    const raw = localStorage.getItem(IDE_STORAGE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Partial<IdeSettings>) : {};
    return { paths: parsed.paths ?? {} };
  } catch {
    return { paths: {} };
  }
}

export function writeSettings(settings: IdeSettings): void {
  localStorage.setItem(IDE_STORAGE_KEY, JSON.stringify(settings));
}
