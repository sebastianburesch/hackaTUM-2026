# CCR-0118 – No evidence snippets for secret findings (SEC-003)

**Requested by:** be-18 · **Status:** accepted (integrator, 2026-11-28) · **Date:** 2026-11-28 · **Priority:** high (Abschnitt 2.6, BE-18 "Secrets nie im Klartext speichern")

## Motivation
`analyze.findings` (backbone, `app/steps/core/analyze_findings.py::_snippets`) stores ±3 lines of HEAD source around
every span of every finding in `findings.snippets`. For `SEC-003` the span is the line of the leaked secret. If the
secret (or the key file) is still in HEAD, its plaintext ends up in `findings.snippets` – and from there in the
report, exports and the UI. BE-18 itself never stores the value (gitleaks runs with `--redact`, the report's
`Secret`/`Match` fields are never read), but it cannot prevent the backbone from re-reading the file.

## Exact change
```diff
 # app/steps/core/analyze_findings.py, _snippets()
         for finding in findings:
+            if finding.rule_id == "SEC-003" or "secret" in finding.tags:
+                continue  # never copy secret lines into snippets (Abschnitt 2.6, BE-18)
             for span in finding.all_spans:
```
BE-18 already tags every `SEC-003` finding with `secret`. Optionally the same guard in any other place that reads
source text for findings (EX-03 report, EX-01 PowerPoint, VS Code extension snippet fallback).

## Affected modules
Backbone (`analyze.findings`); consumers of `findings.snippets` see no snippet for SEC-003 (permalink with commit SHA
and line remain – traceability per Abschnitt 2.3 is kept).

## Migration
None (additive filter). Until accepted, an analysis of a repository whose HEAD still contains a secret stores that
line in `findings.snippets`.
