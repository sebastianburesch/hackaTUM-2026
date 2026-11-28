# CCR-0122 – Persist the ScoringInput; priority/effort file ownership

**Requested by:** be-22 · **Status:** proposed · **Date:** 2026-11-28

## Motivation
1. BE-22 re-scores transformed models with `domain.grading.score`, which needs the exact `ScoringInput` that
   `analyze.scores` (BE-21) built. It is not an artifact, so BE-22 reconstructs it from the `scores` sub-rating
   values plus the repo risk profiles of `complexity.profile` (local adapter `app/steps/simulation/_common.py`).
   The same need exists for BE-25/BE-26 when they re-score.
2. The Steckbrief assigns `app/domain/priority.py` and `rules/grading/effort.yaml` to BE-22, while
   `docs/ownership.yaml` lists `priority.py` as backbone and `effort.yaml` as BE-21. BE-22 therefore keeps
   `priority.py` unchanged (its formula already matches the Steckbrief) and puts the effort heuristic in
   `rules/grading/simulation.yaml`.

## Exact change
```diff
 # app/contracts/artifacts.py
+    SCORES_INPUT = "scores.input"          # ScoringInput, producer BE-21 analyze.scores (S)
 # app/contracts/steps.py – analyze.scores
-        ("scores",),
+        ("scores", "scores.input"),
 # analyze.impact / explain.plan: optional_requires += ("scores.input",)
```
Ownership: move `backend/app/domain/priority.py` to be-22 (or keep backbone and confirm), delete the empty
`rules/grading/effort.yaml` from BE-21's list or hand it to BE-22.

## Affected modules
BE-21 (producer), BE-22, BE-25, BE-26 (consumers), backbone (artifact catalogue, ownership generator).

## Migration
Additive key; `make fixtures`. BE-22 then prefers `scores.input` and drops the reconstruction.
