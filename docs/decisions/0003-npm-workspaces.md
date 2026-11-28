# 0003 – npm workspaces instead of pnpm

**Status:** accepted · **Owner:** backbone

## Context
The guide mentions `pnpm build` for the token build. The development machine and the prototype use npm; pnpm is
not installed.

## Decision
Use **npm workspaces** (`packages/design-tokens`, `packages/api-client`, `frontend`) with one root
`package-lock.json`. `npm run tokens`, `npm run api-client` and the `make` targets replace the pnpm commands.

## Consequences
No additional package manager. `npm ci --ignore-scripts` in CI and in the frontend image.
