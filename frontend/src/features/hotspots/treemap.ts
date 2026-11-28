/** Squarified treemap layout (Bruls, Huizing & van Wijk 2000) – pure, deterministic (sorted by value, then id). */
export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Item {
  id: string;
  value: number;
}

function worst(row: number[], side: number, scale: number): number {
  const sum = row.reduce((a, b) => a + b, 0) * scale;
  const max = Math.max(...row) * scale;
  const min = Math.min(...row) * scale;
  const s2 = side * side;
  return Math.max((s2 * max) / (sum * sum), (sum * sum) / (s2 * min));
}

export function squarify<T extends Item>(items: T[], box: Rect): (T & Rect)[] {
  const sorted = items.filter((i) => i.value > 0).sort((a, b) => b.value - a.value || a.id.localeCompare(b.id));
  const total = sorted.reduce((a, b) => a + b.value, 0);
  if (!total || box.w <= 0 || box.h <= 0) return [];
  const scale = (box.w * box.h) / total;
  const out: (T & Rect)[] = [];
  let rect = { ...box };
  let row: T[] = [];

  const layoutRow = (r: T[]) => {
    const sum = r.reduce((a, b) => a + b.value, 0) * scale;
    const horizontal = rect.w >= rect.h;
    const thickness = horizontal ? sum / rect.h : sum / rect.w;
    let offset = 0;
    for (const item of r) {
      const len = (item.value * scale) / thickness;
      out.push(horizontal ? { ...item, x: rect.x, y: rect.y + offset, w: thickness, h: len } : { ...item, x: rect.x + offset, y: rect.y, w: len, h: thickness });
      offset += len;
    }
    rect = horizontal ? { x: rect.x + thickness, y: rect.y, w: rect.w - thickness, h: rect.h } : { x: rect.x, y: rect.y + thickness, w: rect.w, h: rect.h - thickness };
  };

  for (const item of sorted) {
    const side = Math.min(rect.w, rect.h);
    const next = [...row, item];
    if (row.length === 0 || worst(next.map((i) => i.value), side, scale) <= worst(row.map((i) => i.value), side, scale)) {
      row = next;
    } else {
      layoutRow(row);
      row = [item];
    }
  }
  if (row.length) layoutRow(row);
  return out;
}
