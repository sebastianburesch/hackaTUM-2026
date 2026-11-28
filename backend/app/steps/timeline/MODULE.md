# BE-25 · Timeline & Drift

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 26. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `analyze.timeline` | 5 | history | `timeline.series` | `repo.snapshots` | `scores`, `evolution.process`, `structure.summary` |
| `analyze.drift` | 5 | history | `timeline.drift` | `timeline.series`, `repo.snapshots` | – |
| `explain.view.timeline` | 7 | head | `view.timeline` | `timeline.series` | `timeline.drift` |

## Artefakt-Typen

- `timeline.series` → `app.domain.models.timeline.TimelineSeriesSet`
- `timeline.drift` → `app.domain.models.timeline.DriftReport`
- `view.timeline` → `app.domain.models.views.TimelineView`

## Entwicklung

- Tests: `tests/unit/be-25/`, `tests/integration/be-25/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-25/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-25.md`.
