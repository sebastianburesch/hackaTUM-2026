# CCR-0001 – Repository metadata and effective limits

**Requested by:** BE-01 · **Status:** proposed · **Date:** 2026-11-28

## Motivation

Repository metadata can report the pinned SHA and dates. The worker also receives the requested ref, but the step context drops it, and GitPort has no default-branch lookup. The runner does not pass the shared snapshot or file size settings into repository step parameters.

## Exact change

- Add optional `requested_ref` and `default_branch` fields to `AnalysisRef`. Populate them from the analysis request and mirror metadata through GitPort.
- Pass the effective `PipelineConfig.snapshots` fields into `repository.snapshots` and `PipelineConfig.parse.max_file_bytes` into `repository.inventory`. Explicit step overrides should take precedence.

## Affected modules and migration

BE-01 adopts the supplied values. Snapshot and inventory consumers receive the same artifact schemas. The current producers preserve optional branch fields and support per-step overrides in the meantime.
