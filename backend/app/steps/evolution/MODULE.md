# BE-14 · Evolution

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `model.cochange` | 3 | history | `history.cochange` | `history.commits` | – |
| `analyze.hotspots` | 5 | head | `evolution.hotspots`, `metrics/analyze.hotspots`, `findings/analyze.hotspots` | `history.commits` | `complexity.functions`, `metrics.loc`, `universal.files`, `tests.inventory`, `model.modules` |
| `analyze.calibration` | 5 | head | `evolution.calibration`, `metrics/analyze.calibration` | `history.commits` | `complexity.functions`, `metrics.loc` |
| `analyze.change_coupling` | 5 | head | `metrics/analyze.change_coupling`, `findings/analyze.change_coupling` | `history.cochange`, `model.graph` | `model.modules` |
| `analyze.change_amplification` | 5 | history | `metrics/analyze.change_amplification`, `findings/analyze.change_amplification` | `history.commits`, `model.modules` | – |
| `analyze.change_entropy` | 5 | history | `metrics/analyze.change_entropy` | `history.commits` | – |
| `analyze.szz` | 5 | history | `metrics/analyze.szz`, `findings/analyze.szz` | `history.commits` | `syntax.files`, `metrics.loc`, `model.modules` |
| `analyze.survival` | 5 | history | `evolution.survival`, `metrics/analyze.survival` | `history.commits`, `repo.snapshots` | – |
| `analyze.rework` | 5 | history | `metrics/analyze.rework`, `findings/analyze.rework` | `history.commits` | `model.modules` |
| `analyze.process` | 5 | history | `evolution.process` | `history.commits` | `model.modules`, `tests.inventory`, `metrics/analyze.rework`, `metrics/analyze.change_amplification`, `metrics/analyze.change_entropy` |
| `explain.view.hotspots` | 7 | head | `view.hotspots` | `evolution.hotspots` | `evolution.calibration` |

## Artefakt-Typen

- `history.cochange` → `app.domain.models.history.CoChangeTable`
- `evolution.hotspots` → `app.domain.models.analysis.HotspotTable`
- `metrics/analyze.hotspots` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.hotspots` → `app.domain.models.findings.FindingList`
- `evolution.calibration` → `app.domain.models.analysis.Calibration`
- `metrics/analyze.calibration` → `app.domain.models.metrics.MetricTable`
- `metrics/analyze.change_coupling` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.change_coupling` → `app.domain.models.findings.FindingList`
- `metrics/analyze.change_amplification` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.change_amplification` → `app.domain.models.findings.FindingList`
- `metrics/analyze.change_entropy` → `app.domain.models.metrics.MetricTable`
- `metrics/analyze.szz` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.szz` → `app.domain.models.findings.FindingList`
- `evolution.survival` → `app.domain.models.analysis.SurvivalCurves`
- `metrics/analyze.survival` → `app.domain.models.metrics.MetricTable`
- `metrics/analyze.rework` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.rework` → `app.domain.models.findings.FindingList`
- `evolution.process` → `app.domain.models.analysis.ProcessMetrics`
- `view.hotspots` → `app.domain.models.views.HotspotsView`

## Entwicklung

- Tests: `tests/unit/be-14/`, `tests/integration/be-14/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-14/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-14.md`.
