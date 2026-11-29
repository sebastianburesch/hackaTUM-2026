// WCAG 2.2 AA contrast check for the pairs in tokens.json (Abschnitt 17.5, CI). Exits 1 below the threshold.
// Translucent colours (#rrggbbaa) are composited over the pair's background, or over `surface` for the
// background itself.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const tokens = JSON.parse(readFileSync(join(dirname(fileURLToPath(import.meta.url)), "tokens.json"), "utf8"));

const parse = (hex) => {
  const h = hex.replace("#", "");
  const n = (i) => parseInt(h.slice(i, i + 2), 16);
  return { r: n(0), g: n(2), b: n(4), a: h.length === 8 ? n(6) / 255 : 1 };
};
const over = (top, bottom) => ({
  r: top.r * top.a + bottom.r * (1 - top.a),
  g: top.g * top.a + bottom.g * (1 - top.a),
  b: top.b * top.a + bottom.b * (1 - top.a),
  a: 1,
});
const lum = ({ r, g, b }) => {
  const c = (v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * c(r) + 0.7152 * c(g) + 0.0722 * c(b);
};
const ratio = (a, b) => {
  const [l1, l2] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (l1 + 0.05) / (l2 + 0.05);
};

let failed = 0;
for (const theme of ["light", "dark"]) {
  const palette = tokens.color[theme];
  const surface = parse(palette.surface);
  for (const [fg, bg, min] of tokens.contrast.pairs) {
    const background = over(parse(palette[bg]), surface);
    const foreground = over(parse(palette[fg]), background);
    const value = ratio(foreground, background);
    const ok = value >= min;
    if (!ok) failed += 1;
    console.log(`${ok ? "ok  " : "FAIL"} ${theme.padEnd(5)} ${fg} on ${bg}: ${value.toFixed(2)} (min ${min})`);
  }
}
if (failed) {
  console.error(`${failed} contrast pair(s) below WCAG AA`);
  process.exit(1);
}
