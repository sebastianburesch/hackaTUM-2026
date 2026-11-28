# Integration log

Owned by the integrator; every module may append (shared file). One entry per integration step: what was merged,
which fixtures were replaced by real producers (`make fixtures`), behaviour changes in consumers and how they were
resolved (bug in producer, consumer or fixture), accepted CCRs.

## 2026-11-28 – Backbone (Teil I, B0–B5)

- Backbone delivered: contracts (domain models, artefact catalogue, 116-step manifest, plugin protocols), pipeline
  core with fixture stubs, worker/queue (memory + Postgres), API (all endpoints of 16.1), algorithms library,
  fixtures (repos + artefacts + MSW), frontend shell with UI kit and feature shells, Docker/Compose, CI.
- Verified: skeleton run of `layered-java` through all 7 stages with stub steps (top finding ARCH-001 cycle, grade
  C), determinism (identical report hash for two runs), canary, Postgres queue tests, OpenAPI snapshot, frontend unit
  tests, Playwright smoke test against MSW, image builds.
- Compose end-to-end run (`docker compose up`, hardened read-only worker, real clone of a public GitHub repo,
  SSE through nginx, Playwright against the real stack) found and fixed three issues that unit tests could not see:
  1. Tool scratch directory was below `/data` on the read-only root filesystem → `TOOL_SCRATCH_DIR`
     (`/tmp/reposcope-tools` on the worker's tmpfs).
  2. A job that failed for good left its analysis `running` and never sent `failed` over SSE → the worker loop
     finalises the analysis after the last attempt (also for reaped jobs); regression tests in
     `tests/integration/backbone/test_worker_failures.py`.
  3. nginx resolved `api` only at start-up → 502 after the api container was recreated; it now resolves through
     Docker DNS per request.
- Known leftover: the folder `web/` (previous prototype) could not be deleted because Windows locks native
  `node_modules` binaries in it. It is ignored by git and Docker; delete it manually.
- The backbone is now frozen: changes only via CCR (`docs/contracts/`).

## 2026-11-28 – BE-01 repository and history

- Integrated six live repository steps. The fixture API runs completed with live repository artifacts, and the refreshed MSW fixtures reflect their step status.
- The backend fixture generator still builds hand-authored artifacts. Its only changes were process-dependent ordering of syntax capability sets, so the committed backend fixtures were retained.

## 2026-11-28 – Agent 1 architecture milestone

- Integrated BE-02, BE-03, BE-04, BE-09, BE-10 and BE-11. Regenerated the worker Dockerfile and refreshed affected fixture artifacts and MSW responses.
- The live layered Java run produced ARCH-001 for Order and Payment from real repository, syntax, import, graph and cycle steps. The finding points to `OrderService.java:4` and contains a concrete cut.
- With owner authorization, isolated the stub-only backbone smoke test from registered module implementations and made the registry contract test validate the registered plugins. Both tests passed.
- Fixture generation still has process-dependent ordering for syntax capability sets. Those ordering-only changes were excluded.

## 2026-11-28 – Agent 1 remaining modules

- Integrated BE-05 through BE-08, BE-12 and BE-13. Regenerated the worker Dockerfile, affected backend fixtures and MSW responses.
- Updated two additional backbone test expectations with owner authorization. Failure injection now substitutes the selected step and the finding test checks the rendered title.
- Verified local runs of SCC, Lizard, JSCPD and Syft on the malicious and dependency fixtures. No canary marker was created. Verified the strict cutoff-at-midnight behavior in BE-01.
- Filed CCR-0001 for requested ref and default branch metadata and for passing shared limits into repository steps. These inputs are optional or have module defaults.
