import { analyzeSnapshot } from "../src/server/analyze";
import { buildRankingInput } from "../src/server/ranking-input";
import { writeRankingInput } from "./refresh";

const [root, repo, commit, id, baselineRoot, baselineCommit, ...rest] = process.argv.slice(2);
if (!root || !repo || !commit || !id || !/^[\w.-]+\/[\w.-]+$/.test(repo) || !/^[\da-f]{40}$/i.test(commit)
  || !/^[a-z0-9][a-z0-9-]*$/.test(id) || Boolean(baselineRoot) !== Boolean(baselineCommit) || rest.length
  || (baselineCommit && (!/^[\da-f]{40}$/i.test(baselineCommit) || baselineCommit.toLowerCase() === commit.toLowerCase()))) {
  console.error("Usage: bun run analyze <directory> <owner/repo> <commit-sha> <report-id> [baseline-directory baseline-sha]");
  process.exit(1);
}

const revisions = [];
if (baselineRoot && baselineCommit) revisions.push({ commit: baselineCommit, measurement: await analyzeSnapshot(baselineRoot) });
revisions.push({ commit, measurement: await analyzeSnapshot(root) });
await writeRankingInput(await buildRankingInput({ id, name: repo.split("/")[1]!, repo, current: commit }, root, revisions));
