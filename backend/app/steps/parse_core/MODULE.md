# BE-02 · Universelle & breite Analyse

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 23. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `parse.loc` | 2 | snapshot | `metrics.loc` | `inventory.files` | – |
| `parse.complexity` | 2 | snapshot | `complexity.functions` | `inventory.files` | – |
| `parse.universal` | 2 | snapshot | `universal.files` | `inventory.files` | `complexity.functions`, `syntax.files` |

## Artefakt-Typen

- `metrics.loc` → `app.domain.models.parse.LocTable`
- `complexity.functions` → `app.domain.models.parse.FunctionComplexityTable`
- `universal.files` → `app.domain.models.parse.UniversalIndex`

## Plugins

Exportiere deine Plugins in `LANGUAGE_PLUGINS`. Vertrag: `app/contracts/plugins.py` (`LanguagePlugin`, `BaseLanguagePlugin`, `ImportResolver`, `RepoIndex`). `parse()` muss rein sein (Blob-Cache, Fan-out); Positionen sind `LineSpan` mit Byte-Spalten.

## Entwicklung

- Tests: `tests/unit/be-02/`, `tests/integration/be-02/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-02/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-02.md`.
