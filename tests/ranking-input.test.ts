import { expect, test } from "bun:test";
import { mkdtemp, mkdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { analyzeSnapshot } from "../src/server/analyze";
import { parseSource } from "../src/server/parse";
import { buildRankingInput, rankingBatches, screenRankingCandidates, selectRankingCandidates } from "../src/server/ranking-input";

test("import forms distinguish erased types, runtime-shaped calls and unresolved computed references", () => {
  const parsed = parseSource("packages/a/main.ts", [
    "import type A from './a';",
    "import { type T, type U as V } from './b';",
    "export { type T, actual } from './c';",
    "export type * from './d';",
    "type T = import('./e').T;",
    "const a = import('./f');",
    "const b = require(`./g`);",
    "const c = import(path, './not-a-target');",
    "const d = require(`./${path}`);",
    "import A = require('./h');",
  ].join("\n"));
  expect(parsed.imports.map(({ specifier, kind }) => [specifier, kind])).toEqual([
    ["./a", "typeOnly"], ["./b", "typeOnly"], ["./c", "reExport"], ["./d", "typeOnly"],
    ["./h", "require"], ["./e", "typeOnly"], ["./f", "dynamicImport"], ["./g", "require"],
  ]);
  expect(parsed.omitted).toEqual({ computedScript: 2, wildcardJvm: 0 });
});

test("ranking artifacts separate graph projections, quantify drift and preserve citations in every view", async () => {
  const root = await mkdtemp(join(tmpdir(), "codeatlas-rank-test-"));
  const commits = ["1", "2", "3"].map((digit) => digit.repeat(40));
  const common = {
    "packages/a/é.ts": "import type { B } from '../b/main';\nexport type A = B;\n",
    "packages/b/main.ts": "import '../a/é';\nexport type B = string;\n",
    "packages/c/main.ts": "import '../d/main';\n",
    "packages/d/main.ts": "import '../c/main';\n",
    "packages/e/main.ts": "import '../a/é';\n",
    "packages/e/tooling/helper.ts": "import '../main';\n",
    "packages/e/main.spec.ts": "import '../d/main';\n",
    "packages/x/main.ts": "import './missing';\nimport './style.css';\nimport 'outside';\n",
  };
  const roots = commits.map((commit) => join(root, commit));
  const revisions = [];
  try {
    for (const [index, commit] of commits.entries()) {
      const fixture: Record<string, string> = { ...common };
      if (index > 0) fixture["packages/y/main.ts"] = "export const y = 0;\n";
      if (index > 0) fixture["packages/x/main.ts"] += "import '../y/main';\n".repeat(index === 1 ? 1 : 9);
      for (const [path, contents] of Object.entries(fixture)) {
        const file = join(roots[index]!, path);
        await mkdir(dirname(file), { recursive: true });
        await Bun.write(file, contents);
      }
      revisions.push({ commit, measurement: await analyzeSnapshot(roots[index]!) });
    }
    const repo = { repo: "owner/repo", id: "fixture", name: "Fixture", current: commits[2]!, baseline: commits[0]! };
    const input = await buildRankingInput(repo, roots[2]!, revisions);
    const { graph, coverage } = input.snapshots.at(-1)!;
    expect(graph).toMatchObject({ cyclicComponents: 2, productCyclicComponents: 1, importSites: 14 });
    expect(coverage.outcomes).toMatchObject({ unresolvedLocal: 1, unresolvedAsset: 1, externalOrUnknown: 1, crossModule: 14 });
    expect(coverage.roles.tooling?.files).toBe(1);
    expect(Object.values(coverage.outcomes).reduce((sum, count) => sum + count, 0)).toBe(18);

    const cycles = input.candidates.filter((candidate) => candidate.kind === "cycle");
    const typeCycle = cycles.find(({ members }) => members.includes("packages/a"))!;
    expect(typeCycle.productWitness).toBeNull();
    expect(typeCycle.testedCut.cyclicMembersAfterRemoval).toBe(0);
    const productCycle = cycles.find(({ members }) => members.includes("packages/c"))!;
    expect(productCycle.productWitness).toHaveLength(2);
    for (const edge of productCycle.productWitness!) {
      expect(input.evidence[edge.evidenceId]?.kind).toBe("import");
    }
    expect(typeCycle.history.map(({ overlap }) => overlap?.relation)).toEqual(["sameMembers", "sameMembers"]);

    const growth = input.candidates.find((candidate) => candidate.kind === "boundaryGrowth")!;
    expect(growth.history.map(({ sites, changeInSites }) => [sites, changeInSites])).toEqual([[null, null], [1, 8]]);
    expect(growth.qualifiedAgainst).toEqual([commits[1]!]);
    expect(growth.boundary).toMatchObject({ sites: 9, consumerFiles: 1, targetFiles: 1 });
    expect(input.candidates.some(({ id }) => id === "module:packages/a")).toBe(true);
    expect(input.candidateCounts).toEqual({ total: 4, cycle: 2, moduleCoupling: 1, boundaryGrowth: 1 });
    expect(Object.values(input.evidence).some(({ url }) => url.endsWith("/packages/a/%C3%A9.ts#L1"))).toBe(true);
    for (const ref of Object.values(input.evidence)) {
      const text = await Bun.file(join(roots[2]!, ref.path)).text();
      expect(text.split("\n")[ref.line - 1]?.startsWith(ref.excerpt.split("\n")[0]!)).toBe(true);
      expect(ref.url).toContain(commits[2]!);
    }

    expect(screenRankingCandidates(input).candidates.map(({ id }) => id)).toEqual(input.candidates.map(({ id }) => id));
    const selected = selectRankingCandidates(input, [typeCycle.id, growth.id]);
    expect(new Set(Object.keys(selected.evidence))).toEqual(new Set(selected.candidates.flatMap(({ evidenceIds }) => evidenceIds)));
    expect(() => selectRankingCandidates(input, ["missing"])).toThrow("Unknown ranking candidate IDs");
    const singleSizes = input.candidates.map(({ id }) => Buffer.byteLength(JSON.stringify(selectRankingCandidates(input, [id]))));
    const byteCap = Math.max(...singleSizes) + 100;
    const batches = rankingBatches(input, byteCap);
    expect(batches.length).toBeGreaterThan(1);
    expect(batches.flatMap(({ candidates }) => candidates.map(({ id }) => id))).toEqual(input.candidates.map(({ id }) => id));
    for (const batch of batches) {
      expect(Buffer.byteLength(JSON.stringify(batch) + "\n")).toBeLessThanOrEqual(byteCap);
      expect(new Set(Object.keys(batch.evidence))).toEqual(new Set(batch.candidates.flatMap(({ evidenceIds }) => evidenceIds)));
    }
    const rescanned = [{ ...revisions[0]! }, { ...revisions[1]! }, { commit: commits[2]!, measurement: await analyzeSnapshot(roots[2]!) }];
    expect(JSON.stringify(await buildRankingInput(repo, roots[2]!, rescanned))).toBe(JSON.stringify(input));
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("independent source roots cannot become mutually reachable through the generic src/main bucket", async () => {
  const root = await mkdtemp(join(tmpdir(), "codeatlas-source-roots-"));
  const fixture = {
    "backend/A.java": "package backend;\nimport example.B;\nclass A {}\n",
    "src/main/java/example/B.java": "package example;\nimport backend.A;\nclass B {}\n",
    "client/main.ts": "import '../src/main/web/aux';\n",
    "src/main/web/aux.ts": "import '../../../client/main';\n",
  };
  try {
    for (const [path, contents] of Object.entries(fixture)) {
      const file = join(root, path);
      await mkdir(dirname(file), { recursive: true });
      await Bun.write(file, contents);
    }
    const measurement = await analyzeSnapshot(root);
    expect(measurement.cycles).toEqual([["backend", "src/main/java"], ["client", "src/main/web"]]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("root tsconfig aliases and Python sibling imports preserve resolution provenance", async () => {
  const root = await mkdtemp(join(tmpdir(), "codeatlas-resolution-"));
  const fixture = {
    "tsconfig.json": '{ // root aliases\n "compilerOptions": { "baseUrl": "packages", "paths": {"@local/*":["fallback/*"], "@local/value":["missing", "primary/index"] } } }',
    "packages/start/index.ts": "import '@local/value';\nimport '@local/other';\n",
    "packages/primary/index.ts": "export const value = 1;\n",
    "packages/fallback/value.ts": "export const value = 2;\n",
    "packages/fallback/other.ts": "export const other = 3;\n",
    "packages/start/main.py": "from .. import peer\n",
    "packages/peer.py": "def check(): pass\n",
  };
  try {
    for (const [path, contents] of Object.entries(fixture)) {
      const file = join(root, path);
      await mkdir(dirname(file), { recursive: true });
      await Bun.write(file, contents);
    }
    const measurement = await analyzeSnapshot(root);
    expect(measurement.coverage.resolvedBy).toEqual({ rootTsconfigPath: 2, pythonModule: 1 });
    expect(measurement.outgoing.get("packages/start")?.map(({ to, targetFiles }) => [to, [...targetFiles]])).toEqual([
      ["packages", ["packages/peer.py"]],
      ["packages/fallback", ["packages/fallback/other.ts"]],
      ["packages/primary", ["packages/primary/index.ts"]],
    ]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
