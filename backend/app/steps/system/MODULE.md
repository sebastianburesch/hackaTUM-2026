# BE-27 · System (Multi-Repo)

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 26. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `system.merge` | 1 | head | `repo.head`, `history.commits`, `history.authors`, `inventory.files`, `repo.profile`, `metrics.loc`, `universal.files`, `complexity.functions`, `syntax.files`, `coverage.parse`, `deps.internal`, `deps.external_usage`, `coverage.imports`, `deps.inventory`, `deps.manifests`, `tests.inventory`, `contracts.specs`, `infra.services` | – | – |
| `system.link` | 3 | head | `system.graph` | `contracts.index` | `deps.manifests`, `infra.services`, `history.commits`, `inventory.files` |
| `analyze.system` | 5 | head | `metrics/analyze.system`, `findings/analyze.system` | `system.graph` | `contracts.index`, `deps.manifests`, `history.commits` |
| `explain.view.system` | 7 | head | `view.system` | – | `system.graph`, `contracts.index`, `repo.profile`, `findings.ranked_input` |

## Artefakt-Typen

- `repo.head` → `app.domain.models.history.RepoHead`
- `history.commits` → `app.domain.models.history.CommitLog`
- `history.authors` → `app.domain.models.history.AuthorTable`
- `inventory.files` → `app.domain.models.inventory.FileInventory`
- `repo.profile` → `app.domain.models.inventory.RepoProfile`
- `metrics.loc` → `app.domain.models.parse.LocTable`
- `universal.files` → `app.domain.models.parse.UniversalIndex`
- `complexity.functions` → `app.domain.models.parse.FunctionComplexityTable`
- `syntax.files` → `app.domain.models.syntax.SyntaxIndex`
- `coverage.parse` → `app.domain.models.parse.ParseCoverage`
- `deps.internal` → `app.domain.models.parse.DependencyEdges`
- `deps.external_usage` → `app.domain.models.parse.ExternalUsage`
- `coverage.imports` → `app.domain.models.parse.ImportCoverage`
- `deps.inventory` → `app.domain.models.dependencies.DependencyInventory`
- `deps.manifests` → `app.domain.models.dependencies.ManifestIndex`
- `tests.inventory` → `app.domain.models.testing.TestInventory`
- `contracts.specs` → `app.domain.models.contracts.SpecEndpoints`
- `infra.services` → `app.domain.models.contracts.InfraIndex`
- `system.graph` → `app.domain.models.system.SystemGraph`
- `metrics/analyze.system` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.system` → `app.domain.models.findings.FindingList`
- `view.system` → `app.domain.models.views.SystemView`

## Entwicklung

- Tests: `tests/unit/be-27/`, `tests/integration/be-27/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-27/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-27.md`.
