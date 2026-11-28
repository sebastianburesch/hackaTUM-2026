# BE-08 · Abhängigkeiten

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 23. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `parse.dependencies` | 2 | snapshot | `deps.inventory` | `inventory.files` | – |
| `parse.manifests` | 2 | snapshot | `deps.manifests` | `inventory.files` | – |
| `analyze.outdated` | 5 | head | `metrics/analyze.outdated`, `findings/analyze.outdated` | `deps.manifests` | `deps.inventory` |
| `analyze.licenses` | 5 | head | `findings/analyze.licenses` | `deps.inventory` | `repo.profile` |
| `explain.view.dependencies` | 7 | head | `view.dependencies` | `deps.inventory` | `metrics/analyze.outdated` |

## Artefakt-Typen

- `deps.inventory` → `app.domain.models.dependencies.DependencyInventory`
- `deps.manifests` → `app.domain.models.dependencies.ManifestIndex`
- `metrics/analyze.outdated` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.outdated` → `app.domain.models.findings.FindingList`
- `findings/analyze.licenses` → `app.domain.models.findings.FindingList`
- `view.dependencies` → `app.domain.models.views.DependenciesView`

## Entwicklung

- Tests: `tests/unit/be-08/`, `tests/integration/be-08/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-08/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-08.md`.
