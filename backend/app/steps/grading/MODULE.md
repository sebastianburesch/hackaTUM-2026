# BE-21 · Bewertung

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 26. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `analyze.scores` | 5 | snapshot | `scores` | – | `metrics/*`, `structure.summary`, `complexity.profile`, `knowledge.summary`, `quality.lint`, `tests.summary`, `security.vulns`, `repo.profile`, `coverage.parse`, `coverage.imports`, `contracts.index` |

## Artefakt-Typen

- `scores` → `app.domain.models.scores.ScoreSet`

## Entwicklung

- Tests: `tests/unit/be-21/`, `tests/integration/be-21/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-21/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-21.md`.
