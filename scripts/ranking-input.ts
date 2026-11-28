import { join } from "node:path";
import {
  rankingBatches, screenRankingCandidates, selectRankingCandidates, type RankingInput,
} from "../src/server/ranking-input";

const [id, mode = "--screen", ...args] = process.argv.slice(2);
const [number = "1", maxBytes = "48000"] = args;
const positiveInteger = /^[1-9]\d*$/;
if (!id || !/^[a-z0-9][a-z0-9-]*$/.test(id)
  || !((mode === "--screen" && !args.length) || (mode === "--select" && args.length)
    || (mode === "--batch" && args.length <= 2 && positiveInteger.test(number) && positiveInteger.test(maxBytes)))) {
  console.error("Usage: bun run ranking:input <report-id> [--screen | --select <candidate-id>... | --batch [batch-number] [max-bytes]]");
  process.exit(1);
}

try {
  const input = await Bun.file(join(Bun.env.RANKING_INPUT_DIR ?? "ranking-inputs", `${id}.json`)).json() as RankingInput;
  if (input.schemaVersion !== 1) throw new Error("Unsupported ranking input schema");
  let output;
  if (mode === "--batch") {
    const batches = rankingBatches(input, Number(maxBytes));
    output = batches[Number(number) - 1];
    if (!output) throw new Error(`Batch number must be between 1 and ${batches.length}`);
  } else if (mode === "--select") {
    output = selectRankingCandidates(input, args);
  } else {
    output = screenRankingCandidates(input);
  }
  process.stdout.write(JSON.stringify(output) + "\n");
} catch (error) {
  console.error(error instanceof Error ? error.message : error);
  process.exit(1);
}
