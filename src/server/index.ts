import { readdir } from "node:fs/promises";
import { join } from "node:path";
import dashboard from "../web/index.html";
import type { RepoSpec } from "../model";
import type { RankingInput } from "./ranking-input";
import pinned from "../../scripts/repos.json";

const directory = Bun.env.RANKING_INPUT_DIR ?? "ranking-inputs";
const validId = /^[a-z0-9][a-z0-9-]*$/;
const noCache = { "cache-control": "no-cache" };
const rankingFile = (id: string) => Bun.file(join(directory, `${id}.json`), { type: "application/json" });
const defaultOrder = new Map(pinned.map(({ id }, index) => [id, index]));

const server = Bun.serve({
  hostname: Bun.env.HOST ?? "127.0.0.1",
  port: Number(Bun.env.PORT ?? 3000),
  development: Bun.env.NODE_ENV !== "production" ? { hmr: true } : false,
  routes: {
    "/": dashboard,
    "/api/repositories": {
      async GET() {
        const entries = await readdir(directory, { withFileTypes: true }).catch((error) => {
          if (error.code === "ENOENT") return [];
          throw error;
        });
        const ids = entries.filter((entry) => entry.isFile() && entry.name.endsWith(".json"))
          .map((entry) => entry.name.slice(0, -5)).filter((id) => validId.test(id));
        const repositories = await Promise.all(ids.map(async (id): Promise<RepoSpec> => {
          const input = await rankingFile(id).json() as RankingInput;
          const known = pinned.find((repo) => repo.id === id && repo.repo === input.repository);
          return { id, name: known?.name ?? input.repository.split("/").at(-1) ?? id, repo: input.repository,
            current: input.currentCommit, baseline: input.snapshots.length > 1 ? input.snapshots[0]?.commit : undefined };
        }));
        const order = (id: string) => defaultOrder.get(id) ?? pinned.length;
        repositories.sort((a, b) => order(a.id) - order(b.id) || a.name.localeCompare(b.name));
        return Response.json(repositories, { headers: noCache });
      },
    },
    "/api/repositories/:id/ranking-input": {
      async GET({ params: { id } }) {
        if (validId.test(id)) {
          const file = rankingFile(id);
          if (await file.exists()) return new Response(file, { headers: noCache });
        }
        return Response.json({ error: "Ranking input not found" }, { status: 404, headers: noCache });
      },
    },
  },
});

console.log(`CodeAtlas is running at ${server.url}`);
