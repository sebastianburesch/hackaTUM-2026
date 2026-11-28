# BE-19 · Verträge & Datenfluss

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `parse.openapi` | 2 | snapshot | `contracts.specs` | `inventory.files` | `syntax.files` |
| `parse.infra` | 2 | snapshot | `infra.services` | `inventory.files` | – |
| `model.contracts` | 3 | snapshot | `contracts.index` | `syntax.files`, `model.graph` | `contracts.specs`, `model.architecture`, `inventory.files`, `model.modules` |
| `analyze.contracts` | 5 | snapshot | `metrics/analyze.contracts`, `findings/analyze.contracts` | `contracts.index` | `model.modules` |
| `analyze.dataflow` | 5 | head | `contracts.dataflow` | `contracts.index`, `model.graph`, `syntax.files` | `model.architecture` |
| `explain.view.dataflow` | 7 | head | `view.dataflow` | `contracts.dataflow` | `contracts.index` |

## Artefakt-Typen

- `contracts.specs` → `app.domain.models.contracts.SpecEndpoints`
- `infra.services` → `app.domain.models.contracts.InfraIndex`
- `contracts.index` → `app.domain.models.contracts.ContractIndex`
- `metrics/analyze.contracts` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.contracts` → `app.domain.models.findings.FindingList`
- `contracts.dataflow` → `app.domain.models.analysis.DataFlowSet`
- `view.dataflow` → `app.domain.models.views.DataflowView`

## Entwicklung

- Tests: `tests/unit/be-19/`, `tests/integration/be-19/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-19/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-19.md`.
