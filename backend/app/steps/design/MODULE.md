# BE-12 · Design

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `analyze.cohesion` | 5 | head | `metrics/analyze.cohesion`, `findings/analyze.cohesion` | `syntax.files`, `model.graph` | – |
| `analyze.concerns` | 5 | head | `metrics/analyze.concerns`, `findings/analyze.concerns` | `syntax.files` | `model.graph` |
| `analyze.god_class` | 5 | head | `metrics/analyze.god_class`, `findings/analyze.god_class` | `syntax.files`, `model.graph` | `complexity.functions` |
| `analyze.responsibilities` | 5 | head | `metrics/analyze.responsibilities` | `model.graph`, `model.architecture`, `model.modules` | – |
| `analyze.entity_leak` | 5 | head | `metrics/analyze.entity_leak`, `findings/analyze.entity_leak` | `syntax.files` | `model.architecture` |
| `analyze.design_classes` | 5 | head | `design.classes` | `syntax.files` | `metrics/analyze.cohesion`, `metrics/analyze.concerns`, `metrics/analyze.god_class`, `metrics/analyze.responsibilities` |

## Artefakt-Typen

- `metrics/analyze.cohesion` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.cohesion` → `app.domain.models.findings.FindingList`
- `metrics/analyze.concerns` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.concerns` → `app.domain.models.findings.FindingList`
- `metrics/analyze.god_class` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.god_class` → `app.domain.models.findings.FindingList`
- `metrics/analyze.responsibilities` → `app.domain.models.metrics.MetricTable`
- `metrics/analyze.entity_leak` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.entity_leak` → `app.domain.models.findings.FindingList`
- `design.classes` → `app.domain.models.analysis.ClassDesignTable`

## Entwicklung

- Tests: `tests/unit/be-12/`, `tests/integration/be-12/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-12/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-12.md`.
