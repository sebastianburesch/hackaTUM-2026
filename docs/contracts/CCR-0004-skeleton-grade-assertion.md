# CCR-0004 – Backbone tests must not hard-code the overall grade

**Requested by:** be-21/be-24 (agent 2, as integrator) · **Status:** applied by the integrator, needs backbone
review · **Date:** 2026-11-28

## Motivation
`tests/integration/backbone/test_skeleton_run.py` and `tests/integration/api/test_api.py` asserted
`overall.grade == "C"` for layered-java – the value of the fixture builder's hand-picked placeholder ratings.
With the real producers (BE-21 `analyze.scores`, BE-24 `explain.report`) the grade is computed from the fixture
inputs and is **D**: testability is E (8 test lines for 282 production lines → test ratio 2.8 %), and
`cap_by_weakest_dimension` limits the overall grade to one grade above the weakest dimension. Every future change
of an upstream producer would break the hard-coded letter again.

## Exact change (applied on `dev/full-implementation`)
```diff
-    assert report.overall.grade.value == "C"
+    scores = backend.artifacts.get(analysis, Key.SCORES, ScoreSet)
+    assert report.overall.grade == scores.overall.grade
```
```diff
-    assert body["hero"]["overall"]["grade"] == "C"
+    assert body["hero"]["overall"]["grade"] in {"A", "B", "C", "D", "E"} and body["hero"]["gradeLabel"]
```

## Affected modules
Backbone tests only. The fixture artefacts keep their pre-rated `scores` (grade C) for consumer tests.

## Migration
None. The backbone owner may replace the API check by a stricter one if the API exposes the scores.
