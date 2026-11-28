# CCR-0130 – EX-01: `make pptx-template` target and test paths for renderer modules

**Requested by:** ex-01 · **Status:** accepted (integrator, 2026-11-28) · **Date:** 2026-11-28

## Motivation
1. The backbone `Makefile` target `pptx-template` still prints "provided by EX-01" and exits 1. EX-01 now ships
   the generator (`app/renderers/pptx/__main__.py` → `template.build_template`), but the Makefile is backbone-owned.
2. `scripts/ownership.py` gives renderer modules (`kind != "backend"`) no test globs, so the EX-01 acceptance test
   `backend/tests/unit/pptx/test_pptx.py` lies outside `docs/ownership.yaml`. EX-02/EX-03 have the same gap
   (`tests/unit/sarif/**`, `tests/unit/report/**`, the vendored `tests/fixtures/sarif-2.1.0.schema.json`).

No domain model, artefact type or API changes. The export flow (`exporting.run_export`) is used unchanged: the
module-owned handler `export_pptx.py` loads the extra view models (`DeckContext`) and passes a renderer bound to them.

## Exact change
```diff
 # Makefile
 pptx-template: ## Generic PPTX template (EX-01, Abschnitt 32)
-	@echo "pptx-template is provided by EX-01 (app/renderers/pptx)" && exit 1
+	$(UV) python -m app.renderers.pptx ../packages/design-tokens/dist/pptx-theme.json
```
```diff
 # backend/scripts/ownership.py – EXTRA
-    "ex-01": ["backend/app/worker/handlers/export_pptx.py"],
-    "ex-02": ["backend/app/worker/handlers/export_sarif.py"],
-    "ex-03": ["backend/app/worker/handlers/export_report.py"],
+    "ex-01": ["backend/app/worker/handlers/export_pptx.py", "backend/tests/unit/pptx/**"],
+    "ex-02": [
+        "backend/app/worker/handlers/export_sarif.py",
+        "backend/tests/unit/sarif/**",
+        "backend/tests/fixtures/sarif-2.1.0.schema.json",
+    ],
+    "ex-03": ["backend/app/worker/handlers/export_report.py", "backend/tests/unit/report/**"],
```
then `make ownership`.

## Affected modules
EX-01, EX-02, EX-03 (ownership only); backbone (Makefile, ownership script).

## Migration
None (additive). The PPTX tests `importorskip("pptx")`: CI installs only the default extras, so they run where
the `analysis` extra is installed (`uv sync --all-extras`, worker image). Consider `uv sync --frozen --all-extras`
in CI so renderer tests always run.
