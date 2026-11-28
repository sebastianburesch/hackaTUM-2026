# BE-20 · Visualisierung

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `visualize.layout` | 4 | head | `view.graph.*` | `model.graph`, `model.modules` | `model.architecture`, `metrics.loc`, `contracts.index` |
| `visualize.dsm` | 4 | head | `view.dsm.module` | `model.graph`, `model.modules` | `model.architecture` |
| `visualize.treemap` | 4 | head | `view.treemap` | `model.modules` | `metrics.loc`, `inventory.files` |
| `visualize.filegraph` | 4 | head | `view.filegraph` | `model.graph`, `model.modules` | `history.cochange`, `tests.inventory`, `contracts.index` |
| `visualize.images` | 4 | head | `view.images`, `view.images.*` | `model.graph`, `model.modules` | `model.architecture` |

## Artefakt-Typen

- `view.graph.*` → `app.domain.models.visual.GraphView`
- `view.dsm.module` → `app.domain.models.visual.DsmView`
- `view.treemap` → `app.domain.models.visual.TreemapView`
- `view.filegraph` → `app.domain.models.visual.CompactFileGraph`
- `view.images` → `app.domain.models.visual.ImageSet`
- `view.images.*` → `app.domain.models.common.BinaryArtifact`

## Entwicklung

- Tests: `tests/unit/be-20/`, `tests/integration/be-20/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-20/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-20.md`.
