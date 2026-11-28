# CCR-0117 – Path for imported coverage (Codecov) into the test view

**Requested by:** be-17 · **Status:** proposed · **Date:** 2026-11-28

## Motivation
`TestSummary.imported_coverage` (artifact `tests.summary`) is produced by `analyze.tests` (stage 5, scope SNAPSHOT,
phase B), but the imported data comes from `analyze.coverage_import` (stage 5, scope HEAD, phase C). A phase-B step
cannot read a phase-C output, so `tests.summary.imported_coverage` can never be filled. `analyze.coverage_import`
only provides `metrics/analyze.coverage_import` (numbers), so source and commit SHA – which the Steckbrief requires
to be shown – have no typed home. `QualityTestsView` has no field for the commit.

## Exact change
Option A (preferred, additive): `analyze.coverage_import` additionally provides a typed artifact.

```diff
 # app/contracts/steps.py
 StepSpec(
     "analyze.coverage_import", "be-17", S5, D,
-    (M("analyze.coverage_import"),),
+    ("tests.coverage_import", M("analyze.coverage_import")),
     requires=("tests.inventory",), optional=True, enabled_by_default=False,
 ),
 # app/contracts/artifacts.py
+    TESTS_COVERAGE_IMPORT = "tests.coverage_import"   # → ImportedCoverage (app/domain/models/testing.py)
 # app/domain/models/views.py
 class QualityTestsView(Model):
     imported_coverage_source: str | None = None
     imported_coverage_line_rate: float | None = None
+    imported_coverage_commit: str | None = None
+    imported_coverage_commits_behind: int | None = None
```

`TestSummary.imported_coverage` can then be deprecated (always `None`).

## Local adapter (until accepted)
`analyze.coverage_import` writes `imported_line_rate`, `imported_commits_behind`, `imported_lines` (repo row);
`explain.view.quality_tests` reads them plus `history.commits`, resolves the commit SHA from the same candidate order
(HEAD, then the commits before it) and puts source and commit into `imported_coverage_source`, e.g.
`codecov (Commit 1a2b3c4d5e6f, 1 Commits vor dem analysierten Stand)`. `tests.summary.imported_coverage` stays `None`.

## Affected modules
BE-17 (producer, view), BE-21 (reads `tests.summary.imported_coverage` for `grading.imported_line_rate` – would read
`tests.coverage_import` instead), FE-05 (shows source/commit).

## Migration
Additive: new artifact key + optional view fields; fixtures for `tests.coverage_import` (`make fixtures`), OpenAPI
snapshot and API client regeneration for the view fields.
