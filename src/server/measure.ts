import { components, edgeKey } from "./graph";
import type { ImportKind, ImportRef, ParsedFile } from "./parse";
import { isTest, type Resolution, type ResolutionMethod } from "./resolve";

export type SourceRole = "source" | "test" | "tooling" | "example" | "generated";

export function sourceRole(path: string): SourceRole {
  if (isTest(path) || /(?:^|\/)(?:spec|specs|testing|fixtures|testdata|test-fixtures)(?:\/|$)/.test(path)) return "test";
  if (/(?:^|\/)(?:generated|__generated__)(?:\/|$)|\.generated\.[^.]+$/.test(path)) return "generated";
  if (/(?:^|\/)(?:examples?|samples?|benchmarks?|docs?|demos?|adev)(?:\/|$)/.test(path)) return "example";
  if (/(?:^|\/)(?:scripts|tools|tooling|build|buildSrc|dev-infra|schematics|migrations|preprocessor|\.github|\.ng-dev)(?:\/|$)|(?:^|\/)[^/]+\.config\.[cm]?[jt]s$/.test(path)) return "tooling";
  return "source";
}

type Outcome = Exclude<Resolution["status"], "resolved"> | "sameModule" | "crossModule" | "testTarget";
type Counts<T extends string> = Partial<Record<T, number>>;
type Volume = { files: number; lines: number };
type Coverage = Volume & {
  roles: Partial<Record<SourceRole, Volume>>;
  languages: Record<string, Volume>;
  parseErrorFiles: number;
  outcomes: Counts<Outcome>;
  outcomesBySourceRole: Partial<Record<SourceRole, Counts<Outcome>>>;
  resolvedBy: Counts<ResolutionMethod>;
  omitted: { wildcardJvm: number; computedScript: number };
};

export interface ImportEvidence {
  path: string;
  target: string;
  line: number;
  end: number;
  specifier: string;
  kind: ImportKind;
  sourceRole: SourceRole;
  targetRole: SourceRole;
  resolution: ResolutionMethod;
  parseErrorAtEitherEnd: boolean;
}

export interface Boundary {
  from: string;
  to: string;
  count: number;
  sourceFiles: Set<string>;
  targetFiles: Set<string>;
  kinds: Counts<ImportKind>;
  rolePairs: Record<string, number>;
  languagePairs: Record<string, number>;
  resolvedBy: Counts<ResolutionMethod>;
  productNonTypeSites: number;
  sitesWithParseError: number;
  examples: Map<string, ImportEvidence>;
}

interface TargetFile {
  path: string;
  codeLines: number;
  language: string;
  targetRole: SourceRole;
  sites: number;
  productNonTypeSites: number;
  consumers: Set<string>;
  modules: Map<string, number>;
  examples: Map<string, ImportEvidence>;
}

export const isProductNonType = (ref: ImportEvidence) =>
  ref.sourceRole === "source" && ref.targetRole === "source" && ref.kind !== "typeOnly";
const evidenceStrength = (ref: ImportEvidence) => Number(isProductNonType(ref)) * 2 + Number(!ref.parseErrorAtEitherEnd);
export const examplesOf = (examples: Map<string, ImportEvidence>) =>
  [...examples.values()].sort((a, b) => evidenceStrength(b) - evidenceStrength(a)
    || a.path.localeCompare(b.path) || a.line - b.line || a.target.localeCompare(b.target));

function preferExample(examples: Map<string, ImportEvidence>, key: string, ref: ImportEvidence) {
  const existing = examples.get(key);
  if (!existing || evidenceStrength(existing) < evidenceStrength(ref)) examples.set(key, ref);
}

const coverage = (): Coverage => ({
  files: 0, lines: 0, roles: {}, languages: {}, parseErrorFiles: 0, outcomes: {}, outcomesBySourceRole: {}, resolvedBy: {},
  omitted: { wildcardJvm: 0, computedScript: 0 },
});

function increment<K extends string>(counts: Partial<Record<K, number>>, key: K) {
  counts[key] = (counts[key] ?? 0) + 1;
}

function addFile(summary: Coverage, file: ParsedFile, role: SourceRole) {
  summary.files++;
  summary.lines += file.codeLines;
  const language = summary.languages[file.language] ??= { files: 0, lines: 0 };
  language.files++;
  language.lines += file.codeLines;
  const roleVolume = summary.roles[role] ??= { files: 0, lines: 0 };
  roleVolume.files++;
  roleVolume.lines += file.codeLines;
  summary.parseErrorFiles += Number(file.syntaxError);
  if (!isTest(file.path)) {
    summary.omitted.wildcardJvm += file.omitted.wildcardJvm;
    summary.omitted.computedScript += file.omitted.computedScript;
  }
}

export function createMeasurement(files: Map<string, ParsedFile>, skipped: { oversized: number; binary: number }) {
  const repositoryCoverage = coverage();
  const moduleCoverage = new Map<string, Coverage>();
  const roles = new Map<string, SourceRole>();
  const boundaries = new Map<string, Boundary>();
  const targetFiles = new Map<string, Map<string, TargetFile>>();
  for (const file of files.values()) {
    const role = sourceRole(file.path);
    roles.set(file.path, role);
    const module = moduleCoverage.get(file.module) ?? coverage();
    moduleCoverage.set(file.module, module);
    addFile(repositoryCoverage, file, role);
    addFile(module, file, role);
  }

  function track(file: ParsedFile, spec: ImportRef, resolution: Resolution) {
    const target = resolution.target;
    const from = file.module;
    const to = target?.module;
    const outcome: Outcome = resolution.status !== "resolved" ? resolution.status : isTest(resolution.target.path) ? "testTarget"
      : from === to ? "sameModule" : "crossModule";
    const role = roles.get(file.path)!;
    for (const summary of [repositoryCoverage, moduleCoverage.get(from)!]) {
      increment(summary.outcomes, outcome);
      increment(summary.outcomesBySourceRole[role] ??= {}, outcome);
      if (resolution.status === "resolved") increment(summary.resolvedBy, resolution.method);
    }
    if (resolution.status !== "resolved" || !target || !to || outcome !== "crossModule") return;
    const ref: ImportEvidence = {
      path: file.path, target: target.path, line: spec.line, end: spec.end, specifier: spec.specifier, kind: spec.kind,
      sourceRole: role, targetRole: roles.get(target.path)!,
      resolution: resolution.method,
      parseErrorAtEitherEnd: file.syntaxError || target.syntaxError,
    };
    const product = Number(isProductNonType(ref));
    const key = edgeKey(from, to);
    const boundary = boundaries.get(key) ?? {
      from, to, count: 0, sourceFiles: new Set(), targetFiles: new Set(), kinds: {},
      rolePairs: {}, languagePairs: {}, resolvedBy: {}, productNonTypeSites: 0, sitesWithParseError: 0, examples: new Map(),
    };
    boundaries.set(key, boundary);
    boundary.count++;
    boundary.sourceFiles.add(file.path);
    boundary.targetFiles.add(target.path);
    increment(boundary.kinds, spec.kind);
    increment(boundary.rolePairs, `${ref.sourceRole}→${ref.targetRole}`);
    increment(boundary.languagePairs, `${file.language}→${target.language}`);
    increment(boundary.resolvedBy, resolution.method);
    boundary.productNonTypeSites += product;
    boundary.sitesWithParseError += Number(ref.parseErrorAtEitherEnd);
    // Keep distinct product, type-only and other paths available for evidence selection.
    preferExample(boundary.examples, product ? "product" : spec.kind === "typeOnly" ? "typeOnly" : "other", ref);

    const moduleTargets = targetFiles.get(to) ?? new Map<string, TargetFile>();
    targetFiles.set(to, moduleTargets);
    const hotspot = moduleTargets.get(target.path) ?? {
      path: target.path, codeLines: target.codeLines, language: target.language, targetRole: ref.targetRole,
      sites: 0, productNonTypeSites: 0, consumers: new Set(), modules: new Map(), examples: new Map(),
    };
    moduleTargets.set(target.path, hotspot);
    hotspot.sites++;
    hotspot.productNonTypeSites += product;
    hotspot.consumers.add(file.path);
    hotspot.modules.set(from, (hotspot.modules.get(from) ?? 0) + 1);
    preferExample(hotspot.examples, from, ref);
  }

  function summarize() {
    const nodes = [...moduleCoverage.keys()].sort();
    const edges = [...boundaries.values()].sort((a, b) => a.from.localeCompare(b.from) || a.to.localeCompare(b.to));
    const outgoing = adjacency(edges, "from");
    const incoming = adjacency(edges, "to");
    const productEdges = edges.filter((edge) => edge.productNonTypeSites);
    const productOutgoing = adjacency(productEdges, "from");
    const productIncoming = adjacency(productEdges, "to");
    const productCycles = components(nodes, productOutgoing);
    const cycles = components(nodes, outgoing);
    const edgeById = boundaries;
    const modules = new Map(nodes.map((id) => {
      const inEdges = incoming.get(id) ?? [];
      const outEdges = outgoing.get(id) ?? [];
      const productIn = productIncoming.get(id) ?? [];
      const productOut = productOutgoing.get(id) ?? [];
      const inSites = importSites(inEdges);
      const outSites = importSites(outEdges);
      return [id, {
        inventory: moduleCoverage.get(id)!,
        incoming: {
          modules: inEdges.length, sites: inSites, consumerFiles: filesIn(inEdges, "sourceFiles"),
          touchedFiles: filesIn(inEdges, "targetFiles"), productModules: productIn.length, productNonTypeSites: productSites(inEdges),
          top: strongest(inEdges),
        },
        outgoing: {
          modules: outEdges.length, sites: outSites, sourceFiles: filesIn(outEdges, "sourceFiles"),
          touchedFiles: filesIn(outEdges, "targetFiles"), productModules: productOut.length, productNonTypeSites: productSites(outEdges),
          top: strongest(outEdges),
        },
        hotspots: [...(targetFiles.get(id)?.values() ?? [])].sort((a, b) =>
          b.modules.size - a.modules.size || b.consumers.size - a.consumers.size || b.sites - a.sites || a.path.localeCompare(b.path)).slice(0, 3)
          .map((file) => ({
            path: file.path, codeLines: file.codeLines, language: file.language, role: file.targetRole,
            incomingModules: file.modules.size, consumerFiles: file.consumers.size, importSites: file.sites,
            productNonTypeSites: file.productNonTypeSites,
            shareOfModuleIncomingSites: ratio(file.sites, inSites), evidence: examplesOf(file.examples).slice(0, 3),
          })),
        cyclic: cycles.some((group) => group.includes(id)),
        cyclicInProductGraph: productCycles.some((group) => group.includes(id)),
      }] as const;
    }));
    return {
      coverage: { ...repositoryCoverage, skipped, supportedFilesDiscovered: files.size + skipped.oversized + skipped.binary },
      metrics: {
        modules: nodes.length, modulesWithBoundaries: nodes.filter((node) => outgoing.has(node) || incoming.has(node)).length,
        boundaries: edges.length, importSites: importSites(edges), reciprocalBoundaries: reciprocal(edges),
        cyclicComponents: cycles.length, cyclicModules: cycles.reduce((sum, group) => sum + group.length, 0),
        productBoundaries: productEdges.length, productNonTypeSites: productSites(edges),
        productCyclicComponents: productCycles.length, productCyclicModules: productCycles.reduce((sum, group) => sum + group.length, 0),
      },
      modules, cycles, productCycles, incoming, outgoing, productIncoming, productOutgoing, edgeById,
    };
  }

  return { track, summarize };
}

export type Measurement = ReturnType<ReturnType<typeof createMeasurement>["summarize"]>;

export const ratio = (numerator: number, denominator: number) =>
  denominator ? Math.round(numerator / denominator * 10000) / 10000 : null;

export const importSites = (edges: Boundary[]) => edges.reduce((sum, edge) => sum + edge.count, 0);
export const productSites = (edges: Boundary[]) => edges.reduce((sum, edge) => sum + edge.productNonTypeSites, 0);
export const strongest = (edges: Boundary[]) => [...edges].sort((a, b) => b.count - a.count || b.productNonTypeSites - a.productNonTypeSites
  || a.from.localeCompare(b.from) || a.to.localeCompare(b.to)).slice(0, 3);

export function reciprocal(edges: Boundary[]) {
  const keys = new Set(edges.map(({ from, to }) => edgeKey(from, to)));
  return edges.filter(({ from, to }) => keys.has(edgeKey(to, from))).length;
}

function filesIn(edges: Boundary[], property: "sourceFiles" | "targetFiles") {
  return new Set(edges.flatMap((edge) => [...edge[property]])).size;
}

export function adjacency(edges: Boundary[], by: "from" | "to") {
  const map = new Map<string, Boundary[]>();
  for (const edge of edges) {
    const list = map.get(edge[by]) ?? [];
    list.push(edge);
    map.set(edge[by], list);
  }
  return map;
}

export function reachable(start: string[], graph: Map<string, Boundary[]>, next: "from" | "to") {
  const visited = new Set(start);
  const queue = [...start];
  for (let index = 0; index < queue.length; index++) {
    for (const edge of graph.get(queue[index]!) ?? []) {
      const node = edge[next];
      if (visited.has(node)) continue;
      visited.add(node);
      queue.push(node);
    }
  }
  return visited.size - start.length;
}

export function describeBoundary(edge: Boundary) {
  return {
    from: edge.from, to: edge.to, sites: edge.count, consumerFiles: edge.sourceFiles.size, targetFiles: edge.targetFiles.size,
    importKinds: edge.kinds, rolePairs: edge.rolePairs, languagePairs: edge.languagePairs, resolvedBy: edge.resolvedBy,
    productNonTypeSites: edge.productNonTypeSites,
    sitesWithParseError: edge.sitesWithParseError,
  };
}
