# BE-24 · Explain & Report

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 26. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `explain.rank` | 7 | head | `report.top_findings` | `findings.ranked_input` | – |
| `explain.narrative` | 7 | head | `report.narrative` | `scores`, `report.top_findings`, `findings.ranked_input` | `judge.judgements`, `evolution.calibration`, `timeline.drift`, `report.plan` |
| `explain.report` | 7 | head | `report` | `scores`, `report.top_findings`, `report.plan`, `report.narrative`, `findings.ranked_input` | `model.architecture`, `model.modules`, `evolution.calibration`, `coverage.parse`, `coverage.imports`, `timeline.series`, `timeline.drift`, `judge.judgements`, `judge.module_labels`, `repo.head`, `structure.summary`, `view.llm_usage` |
| `explain.view.overview` | 7 | head | `view.overview` | `report` | `findings.ranked_input`, `timeline.drift`, `view.graph.*` |
| `explain.view.findings_index` | 7 | head | `view.findings_index` | `findings.ranked_input` | `model.modules` |
| `explain.view.dimensions` | 7 | head | `view.dimension.*` | `scores` | `findings.ranked_input` |
| `explain.view.methodology` | 7 | head | `view.methodology` | `report` | `coverage.parse`, `coverage.imports`, `evolution.calibration` |

## Artefakt-Typen

- `report.top_findings` → `app.domain.models.findings.RankedFingerprints`
- `report.narrative` → `app.domain.models.report.NarrativeBundle`
- `report` → `app.domain.models.report.Report`
- `view.overview` → `app.domain.models.views.OverviewView`
- `view.findings_index` → `app.domain.models.views.FindingsIndexView`
- `view.dimension.*` → `app.domain.models.views.DimensionView`
- `view.methodology` → `app.domain.models.views.MethodologyView`

## Entwicklung

- Tests: `tests/unit/be-24/`, `tests/integration/be-24/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-24/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-24.md`.
