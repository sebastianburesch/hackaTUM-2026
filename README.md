# RepoMonitor

RepoMonitor analyses Git repositories – single repositories or whole systems of several repositories – and explains
how maintainable, modular, testable and secure they are: a grade per dimension, the findings to fix first, each with
facts, code excerpts and permalinks. Analyses are deterministic, never execute repository code and work fully
without an LLM.

The specification is [`IMPLEMENTATION_GUIDE_V2.md`](IMPLEMENTATION_GUIDE_V2.md). This repository currently contains
the **backbone (Teil I, milestones B0–B5)**: all contracts, the pipeline with a stub for every step, worker and queue,
the complete API, the algorithms library, fixtures, the frontend shell with UI kit and a placeholder per feature,
Docker and CI. The analysis modules (Teil II) plug into it.

## Quick start

```bash
cp .env.example .env            # set POSTGRES_PASSWORD (and DATABASE_URL accordingly)
make up                         # db, migrate, api, 2 workers, frontend → http://localhost:8080
make scale N=4                  # more workers
```

Until the modules exist, set `PIPELINE_STUB_FIXTURE=layered-java` and `PIPELINE_STUB_FIXTURE_SYSTEM=fullstack-system`
in `.env`: every unimplemented step then emits its fixture artefact, and the UI marks the analysis as "Stub-Daten".

## Development

```bash
make install                    # uv sync (backend) + npm ci (workspaces)
cd backend && uv run uvicorn app.api.main:app --reload     # API on :8000 (in-memory metadata without DATABASE_URL)
cd backend && uv run python -m app.worker                  # worker
npm run dev                     # frontend on :5173, proxies /api to :8000
npm run dev:mock -w @reposcope/frontend                    # frontend against recorded API fixtures (no backend)
```

| Command | Purpose |
|---|---|
| `make lint` / `make typecheck` | ruff, import-linter, ESLint / mypy --strict, tsc |
| `make test` | backend (pytest) and frontend (vitest) tests; Postgres tests run with `DATABASE_URL` |
| `make contracts` · `make canary` · `make determinism` | contract tests, malicious-repo canary, two-run determinism |
| `make e2e` | Playwright smoke test (MSW fixtures; `BASE_URL=…` for a running stack) |
| `make api-client` | export OpenAPI and regenerate `packages/api-client` |
| `make tokens` | build design tokens and run the contrast check |
| `make fixtures` · `make fixtures-frontend` | fixture artefacts · recorded API responses for MSW |
| `make dockerfile` · `make ownership` | regenerate `backend/Dockerfile` · `docs/ownership.yaml` |
| `make ci` | everything the PR pipeline runs except image builds and e2e |

## Layout

```
backend/            Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy/Alembic · Postgres queue
  app/domain/         models and pure logic (algorithms, grading/simulation placeholders)
  app/contracts/      artefact catalogue, step manifest, module registry, plugin protocols
  app/ports/ pipeline/ steps/ adapters/ services/ api/ worker/ bootstrap.py
  rules/              rule, metric and grading catalogues, filters, templates, literature
  tools/              per-module tool fragments for the worker image
  tests/              unit, integration, contract, canary; fixture repos and artefacts
frontend/           React 19 · Vite · Tailwind 4 · TanStack Query · React Router · i18next · MSW
  src/app/            shell: router, layout, feature registry
  src/features/       one folder per feature module
  src/ui/ src/lib/    UI kit and shared helpers
packages/           design-tokens (single source of colours), api-client (generated)
docs/               ADRs, CCRs, ownership, module docs, methodology, integration log
```

## Working on a module

Read your profile in Teil II of the guide, then [`docs/modules/README.md`](docs/modules/README.md). You own exactly
the files listed for your module in [`docs/ownership.yaml`](docs/ownership.yaml) (CI checks this on `mod/<id>`
branches); contract changes go through a CCR ([`docs/contracts/`](docs/contracts/)). Decisions are recorded as ADRs
([`docs/decisions/`](docs/decisions/)).
