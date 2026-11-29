# 0007 – Artefact catalogue additions beyond Abschnitt 14

**Status:** accepted · **Owner:** backbone

## Context
While deriving the artefact catalogue from the step manifest, some keys and producer steps used by the module
profiles (Teil II) had no explicit producer or key in Abschnitt 14.

## Decision
| Key / step | Type | Producer | Reason |
|---|---|---|---|
| `findings.snippets` | `SnippetSet` | backbone `analyze.findings` | Excerpts are cut once at consolidation (head snapshot), so drawer, SARIF, report and VS Code show identical lines without a worktree |
| `duplication.near` | near-duplicate set | BE-13 `analyze.near_duplicates` | MinHash near-duplicates are needed by BE-26 (AI-era indicators) separately from exact clones |
| `design.classes` | `ClassDesignTable` | BE-12 `analyze.design_classes` | Key from Abschnitt 14; the step id was missing |
| `quality.lint` | lint summary | BE-16 `analyze.lint_summary` | Aggregates the per-tool lint metrics into one input for views and grading |
| `view.images.<id>` | `BinaryArtifact` (PNG) | BE-20 | Pre-rendered images for PPTX/report; binary keys are excluded from the JSON schema |

## Consequences
Every key has exactly one producer (contract test). Further keys only via CCR.
