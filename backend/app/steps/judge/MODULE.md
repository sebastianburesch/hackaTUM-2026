# BE-23 · LLM-Schicht

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 26. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `judge.select` | 6 | head | `judge.candidates` | `findings.ranked_input` | – |
| `judge.packets` | 6 | head | `judge.packets` | `judge.candidates`, `findings.ranked_input` | `design.classes`, `model.graph`, `model.modules` |
| `judge.llm` | 6 | head | `judge.raw`, `judge.previews` | `judge.packets` | – |
| `judge.validate` | 6 | head | `judge.judgements` | `judge.raw`, `judge.packets` | – |
| `judge.module_labels` | 6 | head | `judge.module_labels` | `model.modules` | `model.graph`, `syntax.files` |
| `explain.view.llm_usage` | 7 | head | `view.llm_usage` | – | `judge.previews`, `judge.judgements`, `judge.raw` |

## Artefakt-Typen

- `judge.candidates` → `app.domain.models.llm.JudgeCandidates`
- `judge.packets` → `app.domain.models.llm.EvidencePacketSet`
- `judge.raw` → `app.domain.models.llm.LlmRawSet`
- `judge.previews` → `app.domain.models.llm.LlmPreviewSet`
- `judge.judgements` → `app.domain.models.llm.JudgementSet`
- `judge.module_labels` → `app.domain.models.llm.ModuleLabels`
- `view.llm_usage` → `app.domain.models.views.LlmUsageView`

## Entwicklung

- Tests: `tests/unit/be-23/`, `tests/integration/be-23/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-23/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-23.md`.
