# BE-22 · Simulation & Maßnahmen

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 26. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `analyze.impact` | 5 | head | `findings.ranked_input`, `measures.candidates`, `simulator.payload` | `findings.all`, `scores` | `structure.summary`, `model.graph`, `model.modules`, `design.classes`, `duplication.clones`, `duplication.near`, `security.vulns`, `history.ownership`, `evolution.hotspots`, `view.filegraph`, `metrics/analyze.blast_radius`, `metrics/analyze.hotspots` |
| `explain.plan` | 7 | head | `report.plan` | `measures.candidates`, `scores` | `findings.ranked_input` |
| `explain.view.plan` | 7 | head | `view.plan` | `report.plan` | `simulator.payload` |

## Artefakt-Typen

- `findings.ranked_input` → `app.domain.models.findings.FindingList`
- `measures.candidates` → `app.domain.models.measures.MeasureList`
- `simulator.payload` → `app.domain.models.measures.SimulatorPayload`
- `report.plan` → `app.domain.models.measures.MeasurePlan`
- `view.plan` → `app.domain.models.views.PlanView`

## Entwicklung

- Tests: `tests/unit/be-22/`, `tests/integration/be-22/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-22/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-22.md`.
