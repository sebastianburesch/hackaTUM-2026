/**
 * Line remapping (EX-04): map a line of the analysed commit to the working tree using `git diff -U0 <sha> -- <file>`.
 * Hunks `@@ -a,b +c,d @@` shift every later line by (d − b); a line inside a changed hunk can no longer be mapped
 * (returns null → shown as "veraltet").
 */
export interface Hunk {
  oldStart: number;
  oldCount: number;
  newStart: number;
  newCount: number;
}

const HUNK = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/;

export function parseHunks(diff: string): Hunk[] {
  const hunks: Hunk[] = [];
  for (const line of diff.split(/\r?\n/)) {
    const m = HUNK.exec(line);
    if (!m) continue;
    hunks.push({ oldStart: Number(m[1]), oldCount: m[2] === undefined ? 1 : Number(m[2]), newStart: Number(m[3]), newCount: m[4] === undefined ? 1 : Number(m[4]) });
  }
  return hunks;
}

/** New line number for `line` of the old file, or null if the line itself was changed or deleted. */
export function remapLine(line: number, hunks: Hunk[]): number | null {
  let shift = 0;
  for (const h of hunks) {
    // Pure insertion (oldCount 0) sits *after* oldStart.
    const oldEnd = h.oldCount === 0 ? h.oldStart : h.oldStart + h.oldCount - 1;
    if (h.oldCount === 0) {
      if (line > h.oldStart) shift += h.newCount;
      continue;
    }
    if (line < h.oldStart) break;
    if (line <= oldEnd) return null;
    shift += h.newCount - h.oldCount;
  }
  return line + shift;
}

/** Remap a range; null if either end falls into a change. */
export function remapRange(start: number, end: number, hunks: Hunk[]): { start: number; end: number } | null {
  const s = remapLine(start, hunks);
  const e = remapLine(end, hunks);
  return s === null || e === null ? null : { start: s, end: e };
}

/**
 * Fallback when the analysed SHA is not available locally: find the highlighted source line (trimmed) in the current
 * text, nearest to the original position (max. ±`window` lines). Returns the new 1-based line or null.
 */
export function findByText(lines: string[], needle: string, originalLine: number, window = 200): number | null {
  const target = needle.trim();
  if (!target) return null;
  for (let d = 0; d <= window; d += 1) {
    for (const candidate of d === 0 ? [originalLine] : [originalLine - d, originalLine + d]) {
      if (candidate >= 1 && candidate <= lines.length && lines[candidate - 1]?.trim() === target) return candidate;
    }
  }
  return null;
}
