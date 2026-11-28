import { mkdir, rename, rm } from "node:fs/promises";
import { join } from "node:path";
import { analyzeSnapshot } from "../src/server/analyze";
import { buildRankingInput, type RankingInput } from "../src/server/ranking-input";
import { download } from "./download";
import repos from "./repos.json";

export async function writeRankingInput(ranking: RankingInput) {
  const directory = Bun.env.RANKING_INPUT_DIR ?? "ranking-inputs";
  await mkdir(directory, { recursive: true });
  const output = join(directory, `${ranking.reportId}.json`);
  const temporary = `${output}-${crypto.randomUUID()}.tmp`;
  try {
    await Bun.write(temporary, JSON.stringify(ranking) + "\n");
    await rename(temporary, output);
  } finally {
    await rm(temporary, { force: true });
  }
  console.log(`  ${ranking.candidateCounts.total} ranking candidates, ${Object.keys(ranking.evidence).length} evidence references, ${output}`);
}

if (import.meta.main) {
  const requested = process.argv.slice(2);
  if (requested.some((id) => !repos.some((repo) => repo.id === id))) throw new Error("Expected repo id: artemis, spring, angular");
  const selected = requested.length ? repos.filter(({ id }) => requested.includes(id)) : repos;
  for (const { revisions, ...identity } of selected) {
    console.log(`Analyzing ${identity.name}…`);
    const measured = [];
    for (const { commit, date } of revisions) {
      const root = await download(identity.repo, commit);
      measured.push({ commit, date, root, measurement: await analyzeSnapshot(root) });
    }
    const { commit, root } = measured.at(-1)!;
    await writeRankingInput(await buildRankingInput({ ...identity, current: commit }, root, measured));
  }
}
