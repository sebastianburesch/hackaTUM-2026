import { mkdir, rename, rm } from "node:fs/promises";
import repos from "./repos.json";

export async function download(repo: string, commit: string) {
  const dir = `.data/repos/${repo.split("/").at(-1)}-${commit}`;
  if (await Bun.file(`${dir}/.complete`).exists()) return dir;
  const temporary = `${dir}-${process.pid}-${crypto.randomUUID()}`;
  await mkdir(temporary, { recursive: true });
  try {
    const response = await fetch(`https://codeload.github.com/${repo}/tar.gz/${commit}`, {
      signal: AbortSignal.timeout(180_000),
    });
    if (!response.ok || !response.body) throw new Error(`GitHub download failed: ${response.status}`);
    const process = Bun.spawn(["tar", "-xzf", "-", "-C", temporary, "--strip-components=1"], {
      stdin: response.body, stderr: "inherit",
    });
    if (await process.exited) throw new Error(`Could not extract ${repo}@${commit}`);
    await Bun.write(`${temporary}/.complete`, commit);
    try {
      await rename(temporary, dir);
    } catch (error) {
      if (!(await Bun.file(`${dir}/.complete`).exists())) throw error;
    }
    return dir;
  } finally {
    await rm(temporary, { recursive: true, force: true });
  }
}

if (import.meta.main) {
  await Promise.all(repos.flatMap(({ repo, revisions }) =>
    revisions.map(async ({ commit }) => console.log(await download(repo, commit)))));
}
