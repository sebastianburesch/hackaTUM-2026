export const edgeKey = (from: string, to: string) => `${from}\0${to}`;

type DirectedEdge = { from: string; to: string };

export function components(nodes: string[], outgoing: ReadonlyMap<string, readonly DirectedEdge[]>) {
  const visited = new Set<string>();
  const finished: string[] = [];
  const incoming = new Map(nodes.map((node) => [node, [] as string[]]));
  for (const edges of outgoing.values()) {
    for (const edge of edges) incoming.get(edge.to)!.push(edge.from);
  }

  // Iterative Kosaraju keeps large graphs off the call stack.
  for (const node of nodes) {
    if (visited.has(node)) continue;
    const stack = [{ node, next: 0 }];
    visited.add(node);
    while (stack.length) {
      const frame = stack.at(-1)!;
      const edge = outgoing.get(frame.node)?.[frame.next++];
      if (!edge) {
        finished.push(stack.pop()!.node);
      } else if (!visited.has(edge.to)) {
        visited.add(edge.to);
        stack.push({ node: edge.to, next: 0 });
      }
    }
  }

  visited.clear();
  const groups: string[][] = [];
  for (const node of finished.reverse()) {
    if (visited.has(node)) continue;
    const group: string[] = [];
    const pending = [node];
    visited.add(node);
    while (pending.length) {
      const next = pending.pop()!;
      group.push(next);
      for (const parent of incoming.get(next)!) {
        if (visited.has(parent)) continue;
        visited.add(parent);
        pending.push(parent);
      }
    }
    if (group.length > 1) groups.push(group.sort());
  }
  return groups.sort((a, b) => b.length - a.length || a[0]!.localeCompare(b[0]!));
}

export function cycleFrom<T extends DirectedEdge>(weakest: T, peers: Set<string>, outgoing: Map<string, T[]>) {
  const pending = [weakest.to];
  const previous = new Map<string, T>();
  const visited = new Set(pending);
  for (let i = 0; i < pending.length; i++) {
    const node = pending[i]!;
    if (node === weakest.from) break;
    for (const edge of outgoing.get(node) ?? []) {
      if (!peers.has(edge.to) || visited.has(edge.to)) continue;
      previous.set(edge.to, edge);
      visited.add(edge.to);
      pending.push(edge.to);
    }
  }
  const path: T[] = [];
  for (let node = weakest.from; node !== weakest.to;) {
    const edge = previous.get(node)!;
    path.push(edge);
    node = edge.from;
  }
  return [weakest, ...path.reverse()];
}

