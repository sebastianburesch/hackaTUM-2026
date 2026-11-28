# BE-15 · Wissen & Team

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `model.ownership` | 3 | history | `history.ownership` | `history.commits` | `history.authors` |
| `analyze.ownership` | 5 | head | `knowledge.summary`, `metrics/analyze.ownership`, `findings/analyze.ownership` | `history.ownership` | `model.modules`, `evolution.hotspots`, `history.authors` |
| `analyze.conway` | 5 | head | `metrics/analyze.conway`, `findings/analyze.conway` | `history.commits`, `model.modules` | `model.graph`, `history.ownership` |
| `analyze.many_cooks` | 5 | history | `metrics/analyze.many_cooks`, `findings/analyze.many_cooks` | `history.commits` | `history.ownership` |
| `explain.view.team` | 7 | head | `view.team` | `knowledge.summary` | `findings.ranked_input` |

## Artefakt-Typen

- `history.ownership` → `app.domain.models.history.OwnershipTable`
- `knowledge.summary` → `app.domain.models.analysis.KnowledgeSummary`
- `metrics/analyze.ownership` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.ownership` → `app.domain.models.findings.FindingList`
- `metrics/analyze.conway` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.conway` → `app.domain.models.findings.FindingList`
- `metrics/analyze.many_cooks` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.many_cooks` → `app.domain.models.findings.FindingList`
- `view.team` → `app.domain.models.views.TeamView`

## Entwicklung

- Tests: `tests/unit/be-15/`, `tests/integration/be-15/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-15/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-15.md`.
