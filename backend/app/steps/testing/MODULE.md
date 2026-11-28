# BE-17 · Tests

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `parse.tests` | 2 | snapshot | `tests.inventory` | `inventory.files` | `syntax.files`, `deps.internal` |
| `analyze.tests` | 5 | snapshot | `tests.summary`, `metrics/analyze.tests`, `findings/analyze.tests` | `tests.inventory` | `inventory.files`, `syntax.files`, `deps.internal`, `model.modules`, `history.commits`, `metrics.loc` |
| `analyze.coverage_import` | 5 | head | `metrics/analyze.coverage_import` | `tests.inventory` | – |
| `explain.view.quality_tests` | 7 | head | `view.quality.tests` | `tests.summary` | – |

## Artefakt-Typen

- `tests.inventory` → `app.domain.models.testing.TestInventory`
- `tests.summary` → `app.domain.models.testing.TestSummary`
- `metrics/analyze.tests` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.tests` → `app.domain.models.findings.FindingList`
- `metrics/analyze.coverage_import` → `app.domain.models.metrics.MetricTable`
- `view.quality.tests` → `app.domain.models.views.QualityTestsView`

## Entwicklung

- Tests: `tests/unit/be-17/`, `tests/integration/be-17/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-17/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-17.md`.
