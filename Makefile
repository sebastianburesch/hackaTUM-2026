# RepoScope – developer and CI entry points (Abschnitt 19.6). Requires GNU make, Docker Compose v2, uv, Node ≥ 22.
.DEFAULT_GOAL := help
SHELL := /bin/bash

UV      := cd backend && uv run
NPM     := npm
COMPOSE := docker compose
N       ?= 2
M       ?=

.PHONY: help up down scale logs migrate check test-fast test test-backend test-frontend test-module e2e lint typecheck contracts \
        api-client tokens dockerfile ownership pptx-template fixtures fixtures-frontend canary determinism \
        benchmark precompute self-analyze install ci

help: ## Show all targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: ## Install backend (uv) and frontend (npm workspaces) dependencies
	cd backend && uv sync --frozen --all-extras
	$(NPM) ci

# --- Stack -----------------------------------------------------------------------------------------------------------
up: ## Build and start the stack (frontend on :8080)
	$(COMPOSE) up -d --build

down: ## Stop the stack (volumes are kept)
	$(COMPOSE) down

scale: ## Scale workers: make scale N=4
	$(COMPOSE) up -d --scale worker=$(N)

logs: ## Follow logs of all services
	$(COMPOSE) logs -f --tail=200

migrate: ## Apply database migrations (alembic upgrade head)
	$(COMPOSE) run --rm migrate

# --- Quality ---------------------------------------------------------------------------------------------------------
lint: ## ruff, import-linter, ESLint
	$(UV) ruff check .
	$(UV) ruff format --check .
	$(UV) lint-imports
	$(NPM) run lint

typecheck: ## mypy --strict and tsc
	$(UV) mypy app scripts
	$(NPM) run typecheck

check: lint typecheck test-fast ## Fast local gate before every push (Abschnitt 0.5)

test-fast: ## Backend tests without slow ones (canary, determinism) + frontend unit tests
	$(UV) pytest -q -m "not slow"
	$(NPM) run test

test: test-backend test-frontend ## All unit/integration tests

test-backend: ## Backend tests (Postgres tests run when DATABASE_URL is set)
	$(UV) pytest -q

test-frontend: ## Frontend unit tests (vitest)
	$(NPM) run test

test-module: ## Tests of one module: make test-module M=be-14
	@test -n "$(M)" || (echo "usage: make test-module M=<module id>" && exit 2)
	$(UV) python -c "from app.contracts.modules import MODULES; import sys; m={x.id: x for x in MODULES}['$(M)']; print(m.package.rsplit('.',1)[-1] if m.package else '')" \
	  | xargs -I{} sh -c 'cd backend && uv run pytest -q tests/unit/{} tests/integration/{}'

e2e: ## Playwright smoke test (against MSW fixtures; BASE_URL=… for the real stack)
	cd frontend && npx playwright test

contracts: ## Contract tests (catalog, manifest, plugins, OpenAPI snapshot)
	$(UV) pytest -q tests/contract

canary: ## Canary: malicious fixture repo, nothing may be executed
	$(UV) pytest -q tests/canary

determinism: ## Two runs of the same input must produce identical artefacts
	$(UV) pytest -q tests/integration/backbone -k determinism

# --- Generators ------------------------------------------------------------------------------------------------------
api-client: ## Export OpenAPI and regenerate packages/api-client
	$(UV) python -m app.api.export_openapi ../packages/api-client/openapi.json
	$(NPM) run api-client

tokens: ## Build design tokens (CSS, Tailwind, PPTX, VS Code) and run the contrast check
	$(NPM) run tokens

dockerfile: ## Render backend/Dockerfile from the template and the module tool fragments
	$(UV) python -m scripts.build_dockerfile

ownership: ## Regenerate docs/ownership.yaml
	$(UV) python -m scripts.ownership

fixtures: ## Regenerate the hand-built fixture artefacts (later: real producers, Abschnitt 18)
	$(UV) python -m tests.fixtures.build_artifacts

fixtures-frontend: ## Record real API responses as MSW fixtures (+ rounding parity vectors)
	$(UV) python -m scripts.export_frontend_fixtures

pptx-template: ## Generic PPTX template (EX-01, Abschnitt 32)
	$(UV) python -m app.renderers.pptx ../packages/design-tokens/dist/pptx-theme.json

benchmark: ## Calibration benchmark → backend/rules/grading/calibration.json (OPS-01, hours; ARGS="--limit 5")
	$(UV) python ../tools/benchmark/cli.py benchmark $(ARGS)

precompute: ## Precompute Artemis + 2 repos incl. robustness, preset, exports (OPS-01; run in the worker image)
	$(UV) python ../tools/benchmark/cli.py precompute $(ARGS)

self-analyze: ## Dogfooding: analyse this repository, fails on ARCH-* findings (OPS-01)
	$(UV) python ../tools/benchmark/cli.py self-analyze $(ARGS)

# --- CI aggregate ----------------------------------------------------------------------------------------------------
ci: lint typecheck test contracts canary determinism ## Everything the PR pipeline runs (except Docker/e2e)
	$(UV) python -m scripts.build_dockerfile --check
	$(UV) python -m scripts.ownership --check
	$(UV) python -m tests.fixtures.build_artifacts --check
	$(NPM) run check -w @reposcope/design-tokens
