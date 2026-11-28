/**
 * Impact analysis (FE-14) [POC: lib/impact.ts] – "Was passiert, wenn ich diese Datei ändere?", computed in the
 * browser on `view.filegraph`: transitive dependents by distance (reverse BFS), likely co-changes, affected modules,
 * tests and endpoints in the impact area. Pure and deterministic.
 */
export interface CompactGraph {
  paths: string[];
  modules: string[];
  moduleOf: number[];
  edges: [number, number, number][];
  tests: number[];
  endpoints?: Record<string, string[]>;
  cochange?: Record<string, { index: number; probability: number }[]>;
}

export interface Impact {
  dependents: { path: string; distance: number }[];
  cochange: { path: string; probability: number }[];
  modules: string[];
  tests: string[];
  endpoints: string[];
}

export function impactOf(fg: CompactGraph, path: string, maxDistance = 6): Impact | null {
  const start = fg.paths.indexOf(path);
  if (start < 0) return null;
  const reverse: number[][] = fg.paths.map(() => []);
  for (const [a, b] of fg.edges) if (a !== b) reverse[b]?.push(a);
  const distance = new Map<number, number>([[start, 0]]);
  const queue = [start];
  while (queue.length) {
    const v = queue.shift() as number;
    const d = distance.get(v) ?? 0;
    if (d >= maxDistance) continue;
    for (const u of [...(reverse[v] ?? [])].sort((x, y) => x - y)) {
      if (distance.has(u)) continue;
      distance.set(u, d + 1);
      queue.push(u);
    }
  }
  const reached = [...distance.entries()].filter(([v]) => v !== start);
  const testSet = new Set(fg.tests);
  const area = [start, ...reached.map(([v]) => v)];
  return {
    dependents: reached.map(([v, d]) => ({ path: fg.paths[v] ?? "", distance: d })).sort((a, b) => a.distance - b.distance || a.path.localeCompare(b.path)),
    cochange: (fg.cochange?.[String(start)] ?? [])
      .map((p) => ({ path: fg.paths[p.index] ?? "", probability: p.probability }))
      .sort((a, b) => b.probability - a.probability || a.path.localeCompare(b.path)),
    modules: [...new Set(area.map((v) => fg.modules[fg.moduleOf[v] ?? -1]).filter((m): m is string => Boolean(m)))].sort(),
    tests: reached.filter(([v]) => testSet.has(v)).map(([v]) => fg.paths[v] ?? "").sort(),
    endpoints: [...new Set(area.flatMap((v) => fg.endpoints?.[String(v)] ?? []))].sort(),
  };
}
