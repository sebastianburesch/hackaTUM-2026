/**
 * Read-only git access (EX-04): only `rev-parse`, `remote get-url`, `diff`, `merge-base --is-ancestor` and
 * `cat-file -e` are used. No project code is executed; `core.hooksPath`/filters are not involved in these commands.
 */
import { execFile } from "node:child_process";

function git(cwd: string, args: string[]): Promise<{ ok: boolean; out: string }> {
  return new Promise((resolve) => {
    execFile("git", ["-c", "core.fsmonitor=false", ...args], { cwd, maxBuffer: 16 * 1024 * 1024, windowsHide: true }, (error, stdout) => {
      resolve({ ok: !error, out: String(stdout) });
    });
  });
}

export async function repoRoot(cwd: string): Promise<string | null> {
  const r = await git(cwd, ["rev-parse", "--show-toplevel"]);
  return r.ok ? r.out.trim() : null;
}

export async function headSha(root: string): Promise<string | null> {
  const r = await git(root, ["rev-parse", "HEAD"]);
  return r.ok ? r.out.trim() : null;
}

export async function remoteUrl(root: string): Promise<string | null> {
  const r = await git(root, ["remote", "get-url", "origin"]);
  return r.ok ? r.out.trim() : null;
}

export async function hasCommit(root: string, sha: string): Promise<boolean> {
  if (!/^[0-9a-f]{40}$/.test(sha)) return false;
  return (await git(root, ["cat-file", "-e", `${sha}^{commit}`])).ok;
}

export async function isAncestor(root: string, sha: string, head = "HEAD"): Promise<boolean> {
  if (!/^[0-9a-f]{40}$/.test(sha)) return false;
  return (await git(root, ["merge-base", "--is-ancestor", sha, head])).ok;
}

/** `git diff -U0 <sha> -- <file>` against the working tree (empty string if unchanged or unavailable). */
export async function diffSince(root: string, sha: string, relPath: string): Promise<string> {
  if (!/^[0-9a-f]{40}$/.test(sha)) return "";
  const r = await git(root, ["diff", "--no-color", "--no-ext-diff", "--no-textconv", "-U0", sha, "--", relPath]);
  return r.ok ? r.out : "";
}
