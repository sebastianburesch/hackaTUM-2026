/** Normalise a git remote (`git@host:o/r.git`, `ssh://…`, `https://user@host/o/r.git/`) to `https://host/o/r` (lower-case host). */
export function normalizeRemote(remote: string): string | null {
  let text = remote.trim();
  if (!text) return null;
  const scp = /^[\w.-]+@([^:/]+):(.+)$/.exec(text);
  if (scp) text = `https://${scp[1]}/${scp[2]}`;
  text = text.replace(/^ssh:\/\/(?:[^@/]+@)?/, "https://").replace(/^git:\/\//, "https://").replace(/^http:\/\//, "https://");
  let url: URL;
  try {
    url = new URL(text);
  } catch {
    return null;
  }
  const path = url.pathname.replace(/\/+$/, "").replace(/\.git$/, "").replace(/^\/+/, "");
  if (!path.includes("/")) return null;
  return `https://${url.hostname.toLowerCase()}/${path}`;
}

/** True if two repository URLs point to the same repository (owner/repo compared case-insensitively). */
export function sameRepo(a: string, b: string): boolean {
  const x = normalizeRemote(a);
  const y = normalizeRemote(b);
  return x !== null && y !== null && x.toLowerCase() === y.toLowerCase();
}
