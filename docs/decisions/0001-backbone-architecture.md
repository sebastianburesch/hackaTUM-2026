# 0001 – Backbone architecture

**Status:** accepted · **Owner:** backbone

## Context
Part I of the implementation guide asks for a backbone on which ~45 module agents build in parallel without
touching each other's code (Abschnitt 0.4, 6, 7).

## Decision
- **Backend:** Python 3.12, FastAPI, Pydantic v2 (frozen, `extra=forbid`, camelCase aliases), SQLAlchemy Core +
  Alembic on Postgres 16. Hexagonal layers `domain → contracts → ports → pipeline → steps`; adapters are wired only
  in `app.bootstrap`. Ten import-linter contracts enforce the layers and the independence of module packages.
- **Queue:** Postgres (`FOR UPDATE SKIP LOCKED`, `LISTEN/NOTIFY`, advisory locks, heartbeat and reaper); no broker.
- **Pipeline:** a static step manifest (`app/contracts/steps.py`, 116 steps) from which the artefact catalogue and
  its single producer per key are derived. Every step exists from day one as a fixture stub, so the skeleton run
  covers all 7 stages before any module is implemented.
- **Determinism:** canonical JSON (sorted keys, half-up rounding to 6 digits), HeadClock, seeded randomness,
  content-addressed artefact store.
- **Frontend:** React 19, Vite, Tailwind 4 with design tokens, TanStack Query, React Router 7, i18next, MSW.
  Features are discovered from `src/features/*/index.ts` (`FeatureModule`) and validated at start-up.

## Consequences
During the parallel build, modules only added files they owned and contract changes went through change requests;
that process has since been retired (only [the finding-origin contract](../finding-origin-contract.md) is kept).
The in-memory metadata adapter makes the whole pipeline testable without Postgres; Postgres-specific behaviour has
its own test suite (`tests/integration/postgres`, runs when `DATABASE_URL` is set).
