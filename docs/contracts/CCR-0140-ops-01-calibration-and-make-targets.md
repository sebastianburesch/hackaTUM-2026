# CCR-0140 – OPS-01: consume calibration.json, make targets, docs ownership

**Requested by:** ops-01 · **Status:** proposed · **Date:** 2026-11-28

## Motivation
OPS-01 generates `backend/rules/grading/calibration.json` (`make benchmark`), but nothing reads it yet: the
sub-ratings in `rules/grading/*.yaml` keep their `heuristic:*` start values and `DimensionScore.benchmark_percentile`
stays `None` ("besser als X %", BE-21). The make targets `benchmark`, `precompute` and `self-analyze` are backbone
placeholders, and the guide assigns `docs/performance.md`/`docs/ux-tests.md` to OPS-01 although `ownership.yaml`
does not.

## Exact change
1. **Makefile (backbone)** – replace the three placeholders (applied on `mod/ops-01`, behaviour only):
   ```make
   benchmark:    ; $(UV) python ../tools/benchmark/cli.py benchmark
   precompute:   ; $(UV) python ../tools/benchmark/cli.py precompute
   self-analyze: ; $(UV) python ../tools/benchmark/cli.py self-analyze
   ```
2. **BE-21 (owner of `app/steps/grading/`, `rules/grading/model.yaml`)** – if `rules/grading/calibration.json` exists:
   - use `sub_ratings.<id>.points` instead of the YAML points of the same sub-rating id (source
     `benchmark:<calibration_id>` is already accepted by `SOURCE_RE`);
   - use `risk_thresholds.unit_complexity|unit_size` (`moderate`/`high`/`very_high`) and
     `risk_profile_ratings.<metric>.max_share` instead of the Heitlager start table in `app/domain/grading/rating.py`;
   - fill `DimensionScore.benchmark_percentile` from `distributions["dimension:<d>"]` (share of benchmark systems
     with a lower score; helper `percentile_of` in `tools/benchmark/calibrate.py` shows the definition).
   The file is part of the rules directory and therefore of the config hash – a new calibration invalidates caches.
3. **ownership** – add `docs/performance.md` to `ops-01`; until then the generated runtime report lives in
   `benchmark/performance.md`. `docs/ux-tests.md` (results section) is filled by OPS-01 after the UX sessions.

## Affected modules
BE-21 (consumer), OPS-01 (producer), backbone (Makefile, ownership).

## Migration
Additive: without `calibration.json` everything stays as today. After the first `make benchmark` the grades of the
fixtures may move – re-run `make fixtures-frontend` and check the golden/grade assertions (CCR-0004).
