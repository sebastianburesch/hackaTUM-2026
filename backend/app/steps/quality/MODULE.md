# BE-16 · Qualität & Pflege

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `analyze.lint.ruff` | 5 | snapshot | `metrics/analyze.lint.ruff`, `findings/analyze.lint.ruff` | `inventory.files` | `model.modules`, `repo.profile`, `metrics.loc` |
| `analyze.lint.pmd` | 5 | snapshot | `metrics/analyze.lint.pmd`, `findings/analyze.lint.pmd` | `inventory.files` | `model.modules`, `repo.profile`, `metrics.loc` |
| `analyze.lint.checkstyle` | 5 | snapshot | `metrics/analyze.lint.checkstyle`, `findings/analyze.lint.checkstyle` | `inventory.files` | `model.modules`, `repo.profile`, `metrics.loc` |
| `analyze.lint.biome` | 5 | snapshot | `metrics/analyze.lint.biome`, `findings/analyze.lint.biome` | `inventory.files` | `model.modules`, `repo.profile`, `metrics.loc` |
| `analyze.lint.shellcheck` | 5 | snapshot | `metrics/analyze.lint.shellcheck`, `findings/analyze.lint.shellcheck` | `inventory.files` | `model.modules`, `repo.profile`, `metrics.loc` |
| `analyze.lint.hadolint` | 5 | snapshot | `metrics/analyze.lint.hadolint`, `findings/analyze.lint.hadolint` | `inventory.files` | `model.modules`, `repo.profile`, `metrics.loc` |
| `analyze.lint.editorconfig` | 5 | snapshot | `metrics/analyze.lint.editorconfig`, `findings/analyze.lint.editorconfig` | `inventory.files` | `model.modules`, `repo.profile`, `metrics.loc` |
| `analyze.lint_summary` | 5 | snapshot | `quality.lint` | `inventory.files` | `metrics/analyze.lint.*`, `metrics.loc` |
| `analyze.curated_rules` | 5 | snapshot | `metrics/analyze.curated_rules`, `findings/analyze.curated_rules` | `inventory.files` | `syntax.files`, `model.modules` |
| `analyze.coding_standard` | 5 | snapshot | `metrics/analyze.coding_standard`, `findings/analyze.coding_standard` | `syntax.files` | `repo.profile`, `universal.files`, `history.commits`, `model.modules` |
| `analyze.style_consistency` | 5 | snapshot | `quality.style`, `metrics/analyze.style_consistency`, `findings/analyze.style_consistency` | `universal.files` | `model.modules`, `metrics.loc` |
| `analyze.dead_code` | 5 | head | `metrics/analyze.dead_code`, `findings/analyze.dead_code` | `model.graph`, `syntax.files` | `inventory.files`, `history.commits`, `contracts.index`, `model.modules` |
| `explain.view.quality_lint` | 7 | head | `view.quality.lint` | `quality.lint` | `findings.ranked_input`, `repo.profile` |
| `explain.view.care` | 7 | head | `view.care` | – | `quality.style`, `quality.lint`, `evolution.process`, `findings.ranked_input`, `metrics/analyze.outdated` |

## Artefakt-Typen

- `metrics/analyze.lint.ruff` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.lint.ruff` → `app.domain.models.findings.FindingList`
- `metrics/analyze.lint.pmd` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.lint.pmd` → `app.domain.models.findings.FindingList`
- `metrics/analyze.lint.checkstyle` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.lint.checkstyle` → `app.domain.models.findings.FindingList`
- `metrics/analyze.lint.biome` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.lint.biome` → `app.domain.models.findings.FindingList`
- `metrics/analyze.lint.shellcheck` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.lint.shellcheck` → `app.domain.models.findings.FindingList`
- `metrics/analyze.lint.hadolint` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.lint.hadolint` → `app.domain.models.findings.FindingList`
- `metrics/analyze.lint.editorconfig` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.lint.editorconfig` → `app.domain.models.findings.FindingList`
- `quality.lint` → `app.domain.models.analysis.LintSummary`
- `metrics/analyze.curated_rules` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.curated_rules` → `app.domain.models.findings.FindingList`
- `metrics/analyze.coding_standard` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.coding_standard` → `app.domain.models.findings.FindingList`
- `quality.style` → `app.domain.models.analysis.StyleProfile`
- `metrics/analyze.style_consistency` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.style_consistency` → `app.domain.models.findings.FindingList`
- `metrics/analyze.dead_code` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.dead_code` → `app.domain.models.findings.FindingList`
- `view.quality.lint` → `app.domain.models.views.QualityLintView`
- `view.care` → `app.domain.models.views.CareView`

## Entwicklung

- Tests: `tests/unit/be-16/`, `tests/integration/be-16/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-16/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-16.md`.
