# BE-07 · Sprache Kotlin

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 23. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

## Plugins

Exportiere deine Plugins in `LANGUAGE_PLUGINS`. Vertrag: `app/contracts/plugins.py` (`LanguagePlugin`, `BaseLanguagePlugin`, `ImportResolver`, `RepoIndex`). `parse()` muss rein sein (Blob-Cache, Fan-out); Positionen sind `LineSpan` mit Byte-Spalten.

## Entwicklung

- Tests: `tests/unit/be-07/`, `tests/integration/be-07/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-07/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-07.md`.
