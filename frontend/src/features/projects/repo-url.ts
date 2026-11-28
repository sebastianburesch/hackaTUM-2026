/**
 * Client-side mirror of the backend URL validation (`app/domain/repo_url.py`, Abschnitt 8.1) for live feedback.
 * The host allow-list (`ALLOWED_GIT_HOSTS`) is only known to the server; its answer is shown on submit.
 */
const SEGMENT_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
export const REPO_KEY_RE = /^[a-z0-9][a-z0-9_-]{0,31}$/;

export type RepoUrlError = "empty" | "notUrl" | "https" | "credentials" | "port" | "query" | "ownerRepo" | "segment";

export type ParsedRepoUrl = { ok: true; host: string; owner: string; repo: string; slug: string } | { ok: false; error: RepoUrlError };

export function parseRepoUrl(raw: string): ParsedRepoUrl {
  const text = raw.trim();
  if (!text) return { ok: false, error: "empty" };
  let url: URL;
  try {
    url = new URL(text);
  } catch {
    return { ok: false, error: "notUrl" };
  }
  if (url.protocol !== "https:") return { ok: false, error: "https" };
  if (url.username || url.password) return { ok: false, error: "credentials" };
  if (url.port) return { ok: false, error: "port" };
  if (url.search || url.hash || text.includes("?") || text.includes("#")) return { ok: false, error: "query" };
  const host = url.hostname.toLowerCase();
  const segments = url.pathname
    .replace(/^\/+|\/+$/g, "")
    .replace(/\.git$/, "")
    .split("/")
    .filter(Boolean);
  const gitlab = host === "gitlab.com" || host.startsWith("gitlab.");
  if (segments.length < 2 || (!gitlab && segments.length !== 2)) return { ok: false, error: "ownerRepo" };
  if (!segments.every((s) => SEGMENT_RE.test(s))) return { ok: false, error: "segment" };
  const repo = segments[segments.length - 1] ?? "";
  const owner = segments.slice(0, -1).join("/");
  return { ok: true, host, owner, repo, slug: `${owner}/${repo}` };
}

/** Suggested repository key (`backend`, `petclinic-rest`, …) that satisfies the backend pattern. */
export function suggestKey(repo: string, taken: Set<string>): string {
  const base =
    repo
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "-")
      .replace(/^[^a-z0-9]+/, "")
      .slice(0, 28) || "repo";
  let key = base;
  for (let i = 2; taken.has(key); i += 1) key = `${base}-${i}`;
  return key;
}
