// Builds all token outputs from tokens.json (Abschnitt 17.5). No dependencies; deterministic output.
//   dist/tokens.css          CSS variables, light + dark ([data-theme] and prefers-color-scheme)
//   dist/tailwind-theme.css  Tailwind v4 `@theme inline` mapping onto the variables
//   dist/tailwind-preset.cjs Tailwind v3-style preset (for tools that need it)
//   dist/pptx-theme.json     colours as RGB hex, fonts, sizes (python-pptx, WeasyPrint, Graphviz)
//   dist/vscode.json         colours for VS Code decorations
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const tokens = JSON.parse(readFileSync(join(here, "tokens.json"), "utf8"));
const dist = join(here, "dist");
mkdirSync(dist, { recursive: true });

const light = tokens.color.light;
const dark = tokens.color.dark;
const lightKeys = Object.keys(light).sort();
if (JSON.stringify(lightKeys) !== JSON.stringify(Object.keys(dark).sort())) {
  throw new Error("light and dark palettes must define the same tokens");
}

const block = (selector, colors, shadows, scheme) =>
  [
    `${selector} {`,
    `  color-scheme: ${scheme};`,
    ...Object.keys(colors).sort().map((k) => `  --${k}: ${colors[k]};`),
    ...Object.keys(shadows).sort().map((k) => `  --${k === "focus-ring" ? "focus-ring" : `elev-${k}`}: ${shadows[k]};`),
    "}",
  ].join("\n");

const textVars = Object.entries(tokens.font.text)
  .flatMap(([name, t]) => [
    `  --text-${name}: ${t.size};`,
    `  --text-${name}--line-height: ${t.lineHeight};`,
    ...(t.letterSpacing ? [`  --text-${name}--letter-spacing: ${t.letterSpacing};`] : []),
    ...(t.weight ? [`  --text-${name}--font-weight: ${t.weight};`] : []),
  ])
  .join("\n");

const header = "/* Generated from packages/design-tokens/tokens.json – do not edit. */";
const css = [
  header,
  block(":root, [data-theme=\"light\"]", light, tokens.shadow.light, "light"),
  block("[data-theme=\"dark\"]", dark, tokens.shadow.dark, "dark"),
  `@media (prefers-color-scheme: dark) {\n${block(":root:not([data-theme])", dark, tokens.shadow.dark, "dark")
    .split("\n")
    .map((l) => `  ${l}`)
    .join("\n")}\n}`,
  "",
].join("\n\n");
writeFileSync(join(dist, "tokens.css"), css);

const themeColors = lightKeys
  .map((k) => {
    const name = k === "text" ? "fg" : k === "text-secondary" ? "fg-secondary" : k;
    return `  --color-${name}: var(--${k});`;
  });
const radius = Object.entries(tokens.radius).map(([k, v]) => `  --radius-${k}: ${v};`);
const shadows = Object.keys(tokens.shadow.light)
  .filter((k) => k !== "focus-ring")
  .map((k) => `  --shadow-${k}: var(--elev-${k});`);
const tailwind = [
  header,
  "@theme inline {",
  `  --font-sans: ${tokens.font.family.sans};`,
  `  --font-mono: ${tokens.font.family.mono};`,
  `  --spacing: ${tokens.space.unit};`,
  ...themeColors,
  "  --color-nav: var(--nav-bg);",
  "  --color-nav-muted: var(--nav-fg-muted);",
  ...radius,
  ...shadows,
  textVars,
  "}",
  "",
].join("\n");
writeFileSync(join(dist, "tailwind-theme.css"), tailwind);

const preset = `${header.replace("/*", "//").replace(" */", "")}
module.exports = {
  theme: {
    extend: {
      colors: ${JSON.stringify(Object.fromEntries(lightKeys.map((k) => [k, `var(--${k})`])), null, 2).replace(/\n/g, "\n      ")},
      borderRadius: ${JSON.stringify(tokens.radius)},
      fontFamily: { sans: [${JSON.stringify(tokens.font.family.sans)}], mono: [${JSON.stringify(tokens.font.family.mono)}] },
    },
  },
};
`;
writeFileSync(join(dist, "tailwind-preset.cjs"), preset);

const opaque = (hex) => hex.slice(0, 7).toUpperCase();
writeFileSync(
  join(dist, "pptx-theme.json"),
  JSON.stringify(
    {
      $generated: "packages/design-tokens/tokens.json",
      colors: Object.fromEntries(lightKeys.map((k) => [k, opaque(light[k])])),
      fonts: { sans: "Inter", mono: "Consolas" },
      sizes: Object.fromEntries(Object.entries(tokens.font.text).map(([k, t]) => [k, parseFloat(t.size) * 16])),
    },
    null,
    2,
  ) + "\n",
);
writeFileSync(
  join(dist, "vscode.json"),
  JSON.stringify(
    {
      $generated: "packages/design-tokens/tokens.json",
      light: Object.fromEntries(
        ["severity-info", "severity-low", "severity-medium", "severity-high", "severity-critical", "accent-400", "link"].map(
          (k) => [k, light[k]],
        ),
      ),
      dark: Object.fromEntries(
        ["severity-info", "severity-low", "severity-medium", "severity-high", "severity-critical", "accent-400", "link"].map(
          (k) => [k, dark[k]],
        ),
      ),
    },
    null,
    2,
  ) + "\n",
);
console.log(`design tokens: ${lightKeys.length} colours → dist/`);
