# CCR-0003 – Grading/ranking configuration and sub-rating specs reachable from steps

**Requested by:** be-21, be-24 (agent 2) · **Status:** proposed · **Date:** 2026-11-28

## Motivation
1. Steps receive only their own `pipeline.yaml` block (`Params`). The top-level `grading` block (scale, bands, cap
   rule, weights) and the `ranking` block (top_n, diversity) never reach `analyze.scores` (BE-21), `explain.rank`
   (BE-24) or the re-scoring in BE-22/BE-25/BE-26. BE-21 mirrors the defaults in its params (`DEFAULT_GRADING`),
   so changing `pipeline.yaml#grading` has no effect – a silent configuration trap.
2. `score(model: ScoringInput, config: GradingConfig)` has no place for the sub-rating definitions of
   `rules/grading/*.yaml`, although every caller must use the same ones. BE-21 adds a keyword
   `specs: Sequence[SubRatingSpec] = ()` (callers pass `specs_from_catalog(ctx.rules)`).

## Exact change
```diff
 @dataclass(frozen=True)
 class RunInfo:
     ...
+    grading: GradingConfig
+    ranking: RankingConfig
```
(the runner fills both from the loaded `PipelineConfig`; they are already part of the `config_hash`), and

```diff
 class GradingConfig(Model):
     ...
+    sub_ratings: tuple[SubRatingSpec, ...] = ()
+    """Filled by the runner from the rule catalog (``specs_from_catalog``)."""
```
or, alternatively, keep the `specs` keyword of `score` as the official signature.

## Affected modules
Backbone (runner, context, `GradingConfig`); BE-21, BE-22, BE-24, BE-25, BE-26.

## Migration
Additive. After acceptance BE-21/BE-24 drop their mirrored defaults and read `ctx.run.grading` / `ctx.run.ranking`.
