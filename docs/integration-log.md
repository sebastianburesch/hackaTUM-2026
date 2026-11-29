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

## 2026-11-28 – BE-14 Evolution (agent 2)

- Merged `mod/be-14`: all eleven BE-14 steps are real producers now (`history.cochange`, `evolution.hotspots`,
  `evolution.calibration`, `evolution.survival`, `evolution.process`, `view.hotspots`, findings EVO-001…004,
  EVO-006, TST-003). Inputs still come from fixtures where agent 1 has not delivered (`history.commits`,
  `model.*`, `complexity.functions`, `metrics.loc`).
- `make fixtures`: fixture findings EVO-001 got the refined templates (title, severity medium unless rank ≤ 2,
  fix text) and `view.methodology` the BE-14 metric catalog; consumers unchanged, all tests green.
- `make fixtures-frontend`: re-recorded; `version.json` now lists the BE-14 steps as real.
- CCR-0001 (fixture builder passes template variables) – EVO-001 uses `default` guards until accepted.
- CCR-0002 (frozenset serialization depends on `PYTHONHASHSEED`): `syntax.files.json` churn from `make fixtures`
  was reverted by hand and is not part of this integration.

## 2026-11-28 – BE-21 Bewertung (agent 2)

- Merged `mod/be-21` (real `analyze.scores`, real `domain.grading.score`) and `mod/be-14` (modifiability
  sub-ratings in `rules/grading/evolution.yaml`).
- Behaviour change in the fixture builder (consumer of `score`): the overall rating is now the
  **profile-weighted** mean (Abschnitt 26) instead of the placeholder's equal mean. Ratings shift slightly
  (layered-java 3.05 → 3.04, fullstack-backend 3.43 → 3.67, now capped), **all fixture grades unchanged**
  (C, C, D, C). Classified as intended (placeholder → spec), not a producer bug.
- Real `analyze.scores` on the layered-java fixture inputs gives **D** (testability E: 2.8 % test ratio caps the
  overall grade). The skeleton test's grade C still holds because `report` is a stub; it will surface when BE-24
  delivers – see the BE-24 entry.
- CCR-0003: grading/ranking config and sub-rating specs reachable from steps (BE-21 mirrors the defaults).

## 2026-11-28 – BE-24 Explain & Report (agent 2)

- Merged `mod/be-24`: real `explain.rank`, `explain.narrative`, `explain.report` and the views
  `view.overview`, `view.findings_index`, `view.dimension.*`, `view.methodology`.
- Consumer deviation: with real scoring + report the skeleton run of layered-java now yields grade **D** instead of
  the placeholder **C** (testability E caps the overall grade). Classified as **fixture expectation** (the
  hard-coded letter came from the fixture builder's placeholder ratings), not a producer bug. The two backbone
  assertions now compare against the computed scores – CCR-0004, decided with the user.
- ARCH-001 stays the top finding (skeleton and API tests).
- `make fixtures` (unchanged apart from the CCR-0002 churn, reverted) and `make fixtures-frontend` re-recorded:
  overview, methodology and dimension views now come from the real BE-24 steps.

## 2026-11-28 – BE-20 Visualisierung (agent 2)

- Merged `mod/be-20`: real `view.graph.*` (module/dir/file levels), `view.dsm.module`, `view.treemap`,
  `view.filegraph`, `view.images` (+ PNGs). `make dockerfile` regenerated (Graphviz 2.42.2-7+deb12u1 from Debian
  bookworm); canary green.
- Without `dot` (dev machines, tests) `visualize.layout` falls back to a built-in layered layout and records a
  `reduced` coverage note; `visualize.images` is then `not_applicable` (optional step).
- `make fixtures`: no change. `make fixtures-frontend`: graph/DSM/treemap/filegraph responses now come from the
  real producers (built-in layout); the frontend tests stay green. Re-record once the stack runs with `dot`.

## 2026-11-28 – Agent 2 remaining modules (BE-15–19, BE-22, BE-23, BE-25–27, EX-01–03)

- Merged `mod/be-15`, `be-16`, `be-17`, `be-18`, `be-19`, `be-22`, `be-23`, `be-25`, `be-26`, `be-27`, `ex-01`,
  `ex-02`, `ex-03`. Agent 2 is complete; every step of the manifest now has a real producer and the recorded
  layered-java analysis is no longer `stubbed`.
- Environment: a plain `uv sync --frozen` left out the `analysis` extra (tree-sitter, python-pptx), which made mypy
  fail on `lang_java/syntax.py` and broke the parse tests. CI and `make install` now run `uv sync --frozen --all-extras`.
- Merge regression fixed: `6712024` had dropped the skeleton-registry isolation of `test_skeleton_run.py`
  (`1a41e6e`); restored, with the CCR-0004 grade assertion kept.
- `make dockerfile` regenerated (BE-16 linters + Temurin JRE, BE-18 opengrep/gitleaks/trivy, EX-03 Pango/fonts).
  `make canary` and `make determinism` green.
- CCRs accepted by the integrator: CCR-0118 (no snippets for secret findings – `analyze.findings` skips SEC-003 /
  `secret`), CCR-0123 (LLM settings and `llm_calls` wired in `bootstrap.py`), CCR-0130 (`make pptx-template`,
  renderer test paths in ownership), CCR-0131 (`PUBLIC_BASE_URL`), CCR-0126 partially (preset resolution with git
  when creating a comparison; system comparisons still 501).
- Open CCRs: CCR-0117 (imported coverage in `tests.summary`), CCR-0119 (OpenAPI-only operations, behaviour only),
  CCR-0122 (BE-21 should persist the scoring input; owner of `priority.py`/`effort.yaml`), CCR-0127
  (`Manifest.published_version` for SYS-002). Ownership question: `rules/grading/noise.yaml` is be-21 in
  `ownership.yaml`, the BE-25 Steckbrief claims it; BE-25 uses `rules/grading/timeline.yaml` meanwhile.
- `make fixtures`: catalog texts/confidence/fixes of BE-16/17/19/27 changed the hand-built findings (consumer
  unchanged); `syntax.files.json` churn (CCR-0002) reverted.
- `make fixtures-frontend` now records with `OFFLINE_MODE` (it had queried OSV live, so every recording differed).
  Consumer deviations, all classified as **fixture expectations** (placeholder values in FE tests), not producer
  bugs: grade C → D, plan statement, Pareto statement, measure titles, data-flow endpoints, system finding titles,
  security data status, no stub badge. The FE tests now read data-derived texts from the recorded fixtures.
  Hotspots and overview tests were already red on `dev/full-implementation` before this integration.
- Producer issue to decide (BE-14/BE-24): hotspot calibration reports lift 1.3 from a single bugfix commit (p = 0.09)
  and the management summary calls the metric "an der Historie belegt"; the FE only shows "zu wenige Bugfix-Commits"
  when `lift` is null. Needs a minimum bugfix count before a lift is reported (Abschnitt 2.5).
- Not yet wired: LLM uses 2–4 (executive summary, comparison reasoning, measure suggestions) in BE-24/26/22;
  `dot`, jscpd and the linters are not installed on dev machines, so frontend fixtures show the reduced variants.

## 2026-11-28 – OPS-01 Benchmark, Precompute, Performance (agent 3)

- Merged `mod/ops-01`: `tools/benchmark/` (`cli.py benchmark|precompute|self-analyze`, Kalibrierung nach
  alves2010/2011, Performance-Bericht), `benchmark/repos.yaml` (46 Repos), `benchmark/precompute.yaml`
  (Artemis, Keycloak, ThingsBoard), Makefile-Ziele (CCR-0140).
- Self-Analyse grün bis auf Abnahme 33: 10 `ARCH-*`-Findings (ARCH-005/006/008/009, Liste in `docs/modules/ops-01.md`),
  Jaccard 1,0, 1,6 min Erst-, 0,7 min Folgeanalyse.
- Benchmark-Lauf und Precompute auf den großen Repos noch nicht ausgeführt; `calibration.json` wird erst nach
  CCR-0140 (BE-21) gelesen.

## 2026-11-29 – Finding birth certificate (feat/finding-origin)

- `GET /api/v1/analyses/{aid}/findings/{fp}/origin` (CCR-0141): birth commit, snapshot window, merge commit and PR
  per finding, computed on request (`OriginService`, LRU), no pipeline step and no artefact.
- GitPort `BlameOpts.ignore_revs` + `merged_by`, LinkProvider `pull_request_url`; fixture repos can now model a
  `--no-ff` merge (`Commit.branch`/`merge`, existing repos unchanged).
- Finding drawer: section "Birth certificate" after "Code" with commit/PR links and a snapshot timeline; MSW fixtures
  `origin/<fp>` recorded offline.

## 2026-11-29 – Erosion forensics

- `GET /api/v1/analyses/{aid}/erosion` and `…/erosion/{fp}` (CCR-0142): first appearance (lineage) and current shape
  of cycles, layer violations and API bypasses, growth steps, boundary bug fixes since the birth versus before and a
  control group; on request, cached, no pipeline cost. `OriginService.context_for` extracted (behaviour unchanged).
- Frontend feature `erosion`: page with headline and ranking, object detail with both certificates, a line in the
  finding drawer for erosion findings.
- Runtime on Artemis not measured yet (target ≤ 10 s per report; fallback `MAX_OBJECTS = 8`).
