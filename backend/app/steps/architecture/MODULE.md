# BE-10 · Architektur

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `model.architecture` | 3 | snapshot | `model.architecture` | `model.graph`, `model.modules` | `syntax.files`, `inventory.files`, `metrics.loc` |
| `analyze.architecture_conformance` | 5 | snapshot | `metrics/analyze.architecture_conformance`, `findings/analyze.architecture_conformance` | `model.architecture`, `model.graph`, `model.modules` | – |
| `analyze.module_api` | 5 | snapshot | `findings/analyze.module_api` | `model.graph`, `model.modules`, `model.architecture` | `syntax.files` |
| `explain.view.architecture` | 7 | head | `view.architecture.style`, `view.architecture.layers` | `model.architecture` | `model.modules`, `findings.ranked_input` |

## Artefakt-Typen

- `model.architecture` → `app.domain.models.architecture.ArchitectureModel`
- `metrics/analyze.architecture_conformance` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.architecture_conformance` → `app.domain.models.findings.FindingList`
- `findings/analyze.module_api` → `app.domain.models.findings.FindingList`
- `view.architecture.style` → `app.domain.models.views.ArchitectureStyleView`
- `view.architecture.layers` → `app.domain.models.views.ArchitectureLayersView`

## Entwicklung

- Tests: `tests/unit/be-10/`, `tests/integration/be-10/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-10/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-10.md`.
