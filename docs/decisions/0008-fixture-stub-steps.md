# 0008 – Fixture stub steps and the "Stub-Daten" marker

**Status:** accepted · **Owner:** backbone

## Context
B2/B5 require a complete skeleton run before modules exist, and modules develop against fixture artefacts
(Abschnitt 18).

## Decision
- Every step in the manifest is registered. A module that has not implemented its step is served by a
  `FixtureStubStep` that emits the fixture artefact of its key from `tests/fixtures/artifacts/<fixture>/` when
  `PIPELINE_STUB_FIXTURE` (and `PIPELINE_STUB_FIXTURE_SYSTEM`) is set, or for keys listed under `stubs:` in
  `pipeline.yaml`. Without a fixture source, unimplemented steps are left out of the execution plan
  (`ExecutionPlan.missing`, their outputs unavailable to optional consumers); production never shows fixture data.
- Stubbed runs are marked (`step_runs.status = 'stubbed'`, `summary.stubbed = true`) and the UI shows a
  "Stub-Daten" badge in the top bar.
- A real implementation replaces its stub automatically (registry precedence); `make fixtures` regenerates the
  fixture artefacts, later from real producers (integrator).

## Consequences
Consumers can be built and tested before their producers. Stub data can never be mistaken for a real assessment.
