/**
 * Refactoring simulator (FE-09) – the same procedure as BE-22 `simulator.payload` [POC: simulate.py], computed live
 * on `view.filegraph`: propagation cost (MacCormack et al. 2006, visibility matrix incl. diagonal), largest cyclic
 * component, number of cycles (non-trivial SCCs), files and modules in cycles. Pure and deterministic.
 *
 * Until `simulator.payload` is reachable over the API (CCR-0001) the candidate edges are derived here as well:
 * greedy feedback arc set (Eades, Lin & Smyth 1993) per cyclic component, module-crossing edges first.
 */
export type EdgeTuple = [number, number, number];

export interface SimGraph {
  n: number;
  edges: EdgeTuple[];
  moduleOf: number[];
}

export interface SimMetrics {
  propagationCost: number;
  largestCycleSize: number;
  cycleCount: number;
  filesInCycles: number;
  modulesInCycles: number;
}

export interface Candidate {
  rank: number;
  source: number;
  target: number;
  weight: number;
  crossModule: boolean;
}

const key = (a: number, b: number) => `${a}>${b}`;

function adjacency(n: number, edges: EdgeTuple[]): number[][] {
  const adj: number[][] = Array.from({ length: n }, () => []);
  const seen = new Set<string>();
  for (const [a, b] of edges) {
    if (a === b || a < 0 || b < 0 || a >= n || b >= n || seen.has(key(a, b))) continue;
    seen.add(key(a, b));
    adj[a]?.push(b);
  }
  for (const list of adj) list.sort((x, y) => x - y);
  return adj;
}

/** Tarjan's SCC (iterative); components in reverse topological order. */
export function scc(n: number, adj: number[][]): number[][] {
  const index = new Array<number>(n).fill(-1);
  const low = new Array<number>(n).fill(0);
  const onStack = new Array<boolean>(n).fill(false);
  const stack: number[] = [];
  const out: number[][] = [];
  let counter = 0;
  for (let root = 0; root < n; root += 1) {
    if (index[root] !== -1) continue;
    const work: [number, number][] = [[root, 0]];
    while (work.length) {
      const frame = work[work.length - 1] as [number, number];
      const [v, i] = frame;
      if (i === 0) {
        index[v] = low[v] = counter++;
        stack.push(v);
        onStack[v] = true;
      }
      const succ = adj[v] ?? [];
      if (i < succ.length) {
        frame[1] = i + 1;
        const w = succ[i] as number;
        if (index[w] === -1) work.push([w, 0]);
        else if (onStack[w]) low[v] = Math.min(low[v] as number, index[w] as number);
        continue;
      }
      work.pop();
      const parent = work[work.length - 1];
      if (parent) low[parent[0]] = Math.min(low[parent[0]] as number, low[v] as number);
      if (low[v] === index[v]) {
        const comp: number[] = [];
        let w: number;
        do {
          w = stack.pop() as number;
          onStack[w] = false;
          comp.push(w);
        } while (w !== v);
        out.push(comp.sort((a, b) => a - b));
      }
    }
  }
  return out;
}

export function metrics(graph: SimGraph, removed: Set<string> = new Set()): SimMetrics {
  const { n } = graph;
  if (n === 0) return { propagationCost: 0, largestCycleSize: 0, cycleCount: 0, filesInCycles: 0, modulesInCycles: 0 };
  const adj = adjacency(
    n,
    graph.edges.filter(([a, b]) => !removed.has(key(a, b))),
  );
  const comps = scc(n, adj);
  const compOf = new Array<number>(n).fill(0);
  comps.forEach((c, i) => c.forEach((v) => (compOf[v] = i)));
  // Reachability per component (Tarjan yields reverse topological order: successors first).
  const words = Math.ceil(n / 32);
  const reach: Uint32Array[] = comps.map(() => new Uint32Array(words));
  comps.forEach((comp, ci) => {
    const bits = reach[ci] as Uint32Array;
    for (const v of comp) bits[v >>> 5] = (bits[v >>> 5] as number) | (1 << (v & 31));
    for (const v of comp) {
      for (const w of adj[v] ?? []) {
        const cw = compOf[w] as number;
        if (cw === ci) continue;
        const other = reach[cw] as Uint32Array;
        for (let k = 0; k < words; k += 1) bits[k] = (bits[k] as number) | (other[k] as number);
      }
    }
  });
  let visible = 0;
  comps.forEach((comp, ci) => {
    const bits = reach[ci] as Uint32Array;
    let count = 0;
    for (let k = 0; k < words; k += 1) {
      let x = bits[k] as number;
      x -= (x >>> 1) & 0x55555555;
      x = (x & 0x33333333) + ((x >>> 2) & 0x33333333);
      count += (((x + (x >>> 4)) & 0x0f0f0f0f) * 0x01010101) >>> 24;
    }
    visible += count * comp.length;
  });
  const cyclic = comps.filter((c) => c.length > 1);
  const files = new Set(cyclic.flat());
  // Module-level cycles: SCCs of the module graph induced by the remaining file edges.
  const moduleCount = Math.max(0, ...graph.moduleOf) + 1;
  const madj = adjacency(
    moduleCount,
    graph.edges.filter(([a, b]) => !removed.has(key(a, b))).map(([a, b, w]) => [graph.moduleOf[a] ?? -1, graph.moduleOf[b] ?? -1, w] as EdgeTuple),
  );
  const modulesInCycles = scc(moduleCount, madj)
    .filter((c) => c.length > 1)
    .reduce((s, c) => s + c.length, 0);
  return {
    propagationCost: visible / (n * n),
    largestCycleSize: Math.max(0, ...cyclic.map((c) => c.length)),
    cycleCount: cyclic.length,
    filesInCycles: files.size,
    modulesInCycles,
  };
}

/** Greedy FAS (Eades et al.) inside each cyclic component; returns ranked candidate edges (max `limit`). */
export function candidates(graph: SimGraph, limit = 400): Candidate[] {
  const adj = adjacency(graph.n, graph.edges);
  const weight = new Map(graph.edges.map(([a, b, w]) => [key(a, b), w]));
  const out: Omit<Candidate, "rank">[] = [];
  for (const comp of scc(graph.n, adj)) {
    if (comp.length < 2) continue;
    const members = new Set(comp);
    const succ = new Map(comp.map((v) => [v, new Set((adj[v] ?? []).filter((w) => members.has(w)))]));
    const pred = new Map(comp.map((v) => [v, new Set<number>()]));
    for (const [v, s] of succ) for (const w of s) pred.get(w)?.add(v);
    const left: number[] = [];
    const right: number[] = [];
    const remaining = new Set(comp);
    const drop = (v: number) => {
      remaining.delete(v);
      for (const w of succ.get(v) ?? []) pred.get(w)?.delete(v);
      for (const w of pred.get(v) ?? []) succ.get(w)?.delete(v);
    };
    while (remaining.size) {
      let changed = true;
      while (changed) {
        changed = false;
        for (const v of [...remaining].sort((a, b) => a - b)) {
          if (!succ.get(v)?.size) {
            right.unshift(v);
            drop(v);
            changed = true;
          } else if (!pred.get(v)?.size) {
            left.push(v);
            drop(v);
            changed = true;
          }
        }
      }
      if (!remaining.size) break;
      const best = [...remaining].sort((a, b) => (succ.get(b)?.size ?? 0) - (pred.get(b)?.size ?? 0) - ((succ.get(a)?.size ?? 0) - (pred.get(a)?.size ?? 0)) || a - b)[0] as number;
      left.push(best);
      drop(best);
    }
    const order = new Map([...left, ...right].map((v, i) => [v, i]));
    for (const v of comp) {
      for (const w of adj[v] ?? []) {
        if (!members.has(w) || (order.get(w) ?? 0) > (order.get(v) ?? 0)) continue;
        out.push({ source: v, target: w, weight: weight.get(key(v, w)) ?? 1, crossModule: graph.moduleOf[v] !== graph.moduleOf[w] });
      }
    }
  }
  return out
    .sort((a, b) => Number(b.crossModule) - Number(a.crossModule) || a.weight - b.weight || a.source - b.source || a.target - b.target)
    .slice(0, limit)
    .map((c, i) => ({ ...c, rank: i + 1 }));
}

export const edgeKey = key;
