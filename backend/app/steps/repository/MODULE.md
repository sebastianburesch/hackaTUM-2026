# BE-01 · Repository & Historie

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 23. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `repository.fetch` | 1 | history | `repo.head` | – | – |
| `repository.snapshots` | 1 | history | `repo.snapshots` | `repo.head` | – |
| `repository.history` | 1 | history | `history.commits` | `repo.head` | – |
| `repository.identities` | 1 | history | `history.authors` | `history.commits` | – |
| `repository.inventory` | 1 | snapshot | `inventory.files` | – | – |
| `repository.profile` | 1 | snapshot | `repo.profile` | `inventory.files` | – |

## Artefakt-Typen

- `repo.head` → `app.domain.models.history.RepoHead`
- `repo.snapshots` → `app.domain.models.timeline.SnapshotList`
- `history.commits` → `app.domain.models.history.CommitLog`
- `history.authors` → `app.domain.models.history.AuthorTable`
- `inventory.files` → `app.domain.models.inventory.FileInventory`
- `repo.profile` → `app.domain.models.inventory.RepoProfile`

## Entwicklung

- Tests: `tests/unit/be-01/`, `tests/integration/be-01/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-01/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-01.md`.
