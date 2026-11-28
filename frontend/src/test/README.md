# Test support

- `setup.ts` – vitest setup (jest-dom matchers, i18n).
- `rounding-vectors.json` – rounding parity vectors produced by the backend
  (`app.domain.canonical.round_half_up`). Regenerate with `make fixtures-frontend` when the rounding
  rule changes (Abschnitt 13.8); `src/lib/rounding.test.ts` checks the frontend against them.
- Page tests render against the recorded API fixtures via `src/mocks/server.ts` (MSW, Node).
