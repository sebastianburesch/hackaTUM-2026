// ESLint (Abschnitt 20): strict TS, no `any`, feature boundaries (features/<a> never imports features/<b>),
// no hard-coded colours in TSX (colours come from design tokens), hooks rules.
import js from "@eslint/js";
import boundaries from "eslint-plugin-boundaries";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "public", "src/mocks/fixtures", "playwright-report", "test-results"] },
  js.configs.recommended,
  ...tseslint.configs.strict,
  {
    files: ["src/**/*.{ts,tsx}"],
    plugins: { boundaries, "react-hooks": reactHooks },
    settings: {
      "boundaries/elements": [
        { type: "app", pattern: "src/app/*" },
        { type: "feature", pattern: "src/features/*", capture: ["feature"] },
        { type: "ui", pattern: "src/ui/*" },
        { type: "lib", pattern: "src/lib/*" },
        { type: "mocks", pattern: "src/mocks/*" },
      ],
      "import/resolver": { node: { extensions: [".ts", ".tsx", ".js", ".json"] } },
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "@typescript-eslint/no-explicit-any": "error",
      "boundaries/element-types": [
        "error",
        {
          default: "allow",
          rules: [
            { from: ["feature"], disallow: [["feature", { feature: "!${from.feature}" }]] },
            { from: ["ui", "lib"], disallow: ["feature", "app"] },
          ],
        },
      ],
      "no-restricted-syntax": [
        "error",
        {
          selector: "Literal[value=/#[0-9a-fA-F]{6}|^#[0-9a-fA-F]{3}$|rgba?[(]/]",
          message: "No hard-coded colours – use design tokens (CSS variables / Tailwind token classes).",
        },
      ],
    },
  },
);
