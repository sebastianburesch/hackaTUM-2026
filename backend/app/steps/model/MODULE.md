# BE-09 · Modell & Module

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `model.graph` | 3 | snapshot | `model.graph` | `syntax.files`, `deps.internal`, `inventory.files` | `metrics.loc`, `repo.profile` |
| `model.modules` | 3 | snapshot | `model.modules`, `metrics/model.modules` | `model.graph`, `inventory.files` | `syntax.files`, `metrics.loc`, `repo.profile` |

## Artefakt-Typen

- `model.graph` → `app.domain.models.graph.CodeGraph`
- `model.modules` → `app.domain.models.graph.ModulePartition`
- `metrics/model.modules` → `app.domain.models.metrics.MetricTable`

## Entwicklung

- Tests: `tests/unit/be-09/`, `tests/integration/be-09/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-09/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-09.md`.
