# CCR-0001 – Fixture builder passes template variables to module findings

**Requested by:** be-14 (agent 2) · **Status:** proposed · **Date:** 2026-11-28

## Motivation
`tests/fixtures/build_artifacts.py` builds the fixture finding EVO-001 (`analyze.hotspots`, around line 1862) with
`fb.add(...)` but **without `template_vars`**. Rule templates are rendered with `StrictUndefined`, so any module that
refines its templates with variables (as Abschnitt 13.6 intends, e.g. `{{ name }}`) breaks `make fixtures`.
BE-14 currently works around this with `default`/`is defined` guards in `rules/catalog/evolution.yaml` (EVO-001).
The same will hit every module whose rule the fixture builder emits without variables (ARCH-003, CON-003, DES-*,
PAT-001, TST-001, SYS-*, CON-002 …).

## Exact change
Pass the variables the real producer passes. For EVO-001:

```diff
         fb.add(
             rule_id="EVO-001",
             entities=(file_id(ps),),
             primary_span=self.span(ps, 1, len(psf.lines) - 1),
+            template_vars={"name": "PaymentService.java", "path": ps, "revisions": rev,
+                           "complexity": 19.0, "rank": 1},
             facts=(...),
         )
```

General rule for the builder: every `fb.add` passes the variable set documented in the owning module's step
(the module lists it in `docs/modules/<id>.md`).

## Affected modules
Backbone (fixture builder); all rule owners whose rules appear in fixture findings. Consumers are unaffected
(only `title`/`summary` text of fixture findings changes).

## Migration
`make fixtures`, `make fixtures-frontend`. After acceptance BE-14 removes the guards from EVO-001.
