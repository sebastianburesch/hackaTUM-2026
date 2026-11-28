# BE-11 · Struktur

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `analyze.cycles` | 5 | snapshot | `metrics/analyze.cycles`, `findings/analyze.cycles` | `model.graph`, `model.modules` | `metrics.loc`, `model.architecture` |
| `analyze.coupling` | 5 | snapshot | `metrics/analyze.coupling`, `findings/analyze.coupling` | `model.graph`, `model.modules` | – |
| `analyze.propagation_cost` | 5 | snapshot | `metrics/analyze.propagation_cost` | `model.graph`, `model.modules` | – |
| `analyze.blast_radius` | 5 | head | `metrics/analyze.blast_radius`, `findings/analyze.blast_radius` | `model.graph` | `history.cochange`, `model.modules` |
| `analyze.erosion` | 5 | snapshot | `metrics/analyze.erosion`, `findings/analyze.erosion` | `model.modules` | `model.graph` |
| `analyze.structure_summary` | 5 | snapshot | `structure.summary` | `model.graph`, `model.modules` | `metrics/analyze.cycles`, `metrics/analyze.propagation_cost`, `metrics/analyze.coupling`, `metrics/analyze.erosion`, `metrics/analyze.architecture_conformance`, `metrics.loc` |
| `explain.view.architecture_insights` | 7 | head | `view.architecture.insights` | `model.graph`, `model.modules` | `structure.summary`, `findings.ranked_input` |

## Artefakt-Typen

- `metrics/analyze.cycles` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.cycles` → `app.domain.models.findings.FindingList`
- `metrics/analyze.coupling` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.coupling` → `app.domain.models.findings.FindingList`
- `metrics/analyze.propagation_cost` → `app.domain.models.metrics.MetricTable`
- `metrics/analyze.blast_radius` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.blast_radius` → `app.domain.models.findings.FindingList`
- `metrics/analyze.erosion` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.erosion` → `app.domain.models.findings.FindingList`
- `structure.summary` → `app.domain.models.analysis.StructureSummary`
- `view.architecture.insights` → `app.domain.models.views.ArchitectureInsightsView`

## Entwicklung

- Tests: `tests/unit/be-11/`, `tests/integration/be-11/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-11/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-11.md`.
