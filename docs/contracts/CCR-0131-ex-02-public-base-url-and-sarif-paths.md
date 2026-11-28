# CCR-0131 – EX-02: `PUBLIC_BASE_URL` setting (SARIF `helpUri`) and test-path ownership

**Requested by:** ex-02 · **Status:** accepted (integrator, 2026-11-28) · **Date:** 2026-11-28

## Motivation
1. The Steckbrief requires `rules[].helpUri` pointing to the methodology page. SARIF `helpUri` must be an absolute
   URI, but the backend does not know the public URL of the web UI. The `export_sarif` handler already reads
   `settings.public_base_url` via `getattr` (forward compatible) and omits `helpUri`/`informationUri` while it is
   missing; the SARIF stays schema-valid either way.
2. The vendored schema `backend/tests/fixtures/sarif-2.1.0.schema.json` (Steckbrief: owned by EX-02) and the test
   `backend/tests/unit/sarif/test_sarif.py` are outside `docs/ownership.yaml` (renderer modules get no test globs).

## Exact change
```diff
 # backend/app/settings.py
 class Settings:
+    public_base_url: str | None = None
+    """Absolute URL of the web UI (e.g. https://reposcope.example); used for links in exports."""
 ...
+        public_base_url=_str("PUBLIC_BASE_URL"),
```
Ownership: see CCR-0130 (`ex-02` EXTRA gets `backend/tests/unit/sarif/**` and
`backend/tests/fixtures/sarif-2.1.0.schema.json`), then `make ownership`.

The methodology route anchor used is `<PUBLIC_BASE_URL>/methodology#rule-<RULE-ID>`; FE-11 should render
`id="rule-<RULE-ID>"` on each rule row (or the integrator adjusts the pattern in `app/renderers/sarif/renderer.py`).

## Affected modules
EX-02 (consumer), backbone (settings), FE-11 (anchor ids), docker-compose/.env docs.

## Migration
Additive, optional setting; no API or fixture changes.
