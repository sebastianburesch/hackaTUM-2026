# BE-13 · Komplexität & Duplikation

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `analyze.complexity_profile` | 5 | snapshot | `complexity.profile`, `metrics/analyze.complexity_profile` | `complexity.functions` | `syntax.files`, `universal.files`, `metrics.loc`, `model.modules` |
| `analyze.complexity_findings` | 5 | head | `findings/analyze.complexity_findings` | `complexity.functions` | `syntax.files`, `model.modules` |
| `analyze.duplication` | 5 | snapshot | `duplication.clones`, `metrics/analyze.duplication`, `findings/analyze.duplication` | `inventory.files` | `model.modules`, `metrics.loc` |
| `analyze.near_duplicates` | 5 | snapshot | `duplication.near`, `metrics/analyze.near_duplicates` | `universal.files` | `model.modules` |
| `explain.view.quality_complexity` | 7 | head | `view.quality.complexity` | `complexity.profile` | `duplication.clones`, `duplication.near`, `findings.ranked_input` |

## Artefakt-Typen

- `complexity.profile` → `app.domain.models.analysis.RiskProfiles`
- `metrics/analyze.complexity_profile` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.complexity_findings` → `app.domain.models.findings.FindingList`
- `duplication.clones` → `app.domain.models.analysis.CloneIndex`
- `metrics/analyze.duplication` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.duplication` → `app.domain.models.findings.FindingList`
- `duplication.near` → `app.domain.models.analysis.NearDuplicateIndex`
- `metrics/analyze.near_duplicates` → `app.domain.models.metrics.MetricTable`
- `view.quality.complexity` → `app.domain.models.views.QualityComplexityView`

## Entwicklung

- Tests: `tests/unit/be-13/`, `tests/integration/be-13/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-13/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-13.md`.
