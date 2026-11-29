# 0009 – Frontend toolchain and minimal shell features

**Status:** accepted · **Owner:** backbone

## Decision
- **Versions:** React 19.3, Vite 8.4, Tailwind 4.3 (`@tailwindcss/vite`), TypeScript 5.9, **Vitest 5.0** (Vitest 3
  bundles Vite 6, whose plugin types are incompatible with Vite 8), Playwright, MSW 2.
- **tailwind-merge** is extended with the token font sizes (`text-h1`, `text-display`, …). Without this it treats them
  as colours and drops them next to a colour class (`src/lib/cn.ts`, tested).
- **Lint:** `eslint-plugin-boundaries` (features never import other features; `ui`/`lib` never import features or the
  shell), no `any`, no hard-coded colours.
- **Minimal features shipped by the backbone** (B5: the shell shows the skeleton report): project list and creation
  (FE-01), SSE run page (FE-01), overview (FE-02), findings list and finding drawer (FE-12), entity drawer (FE-12),
  command palette without `cmdk` (FE-13). They are deliberately small; their owners replace them. All other features
  ship a "Wird gebaut" placeholder page.
- **Mocks:** MSW serves the *recorded real API responses* (`make fixtures-frontend`), not hand-written JSON.

## Consequences
`npm run dev:mock` works without a backend; the shell test and the Playwright smoke test run against the same
fixtures; with `BASE_URL` the smoke test runs against the real stack.
