# BE-18 · Security

Steckbrief: `IMPLEMENTATION_GUIDE_V2.md`, Abschnitt 24. Lies außerdem Abschnitt 0–6, 11–14, 18 und 20.

## Vertrag (vom Backbone festgelegt)

Die Deklarationen stehen in `app/contracts/steps.py`; der echte Schritt muss `id`, `module_id`, `stage`, `scope`, `provides` und `analysis_kinds` exakt übernehmen. Zusätzliche `requires` sind erlaubt (die Registry prüft die Reihenfolge).

| Schritt | Stufe | Scope | Liefert | Benötigt | Optional |
|---|---|---|---|---|---|
| `analyze.security.deps` | 5 | head | `security.vulns`, `metrics/analyze.security.deps`, `findings/analyze.security.deps` | `deps.inventory` | `deps.manifests`, `deps.external_usage`, `syntax.files` |
| `analyze.security.sast` | 5 | head | `metrics/analyze.security.sast`, `findings/analyze.security.sast` | `inventory.files` | `repo.profile`, `deps.manifests`, `model.modules` |
| `analyze.security.secrets` | 5 | history | `metrics/analyze.security.secrets`, `findings/analyze.security.secrets` | – | – |
| `analyze.security.config` | 5 | head | `metrics/analyze.security.config`, `findings/analyze.security.config` | `inventory.files` | – |
| `explain.view.security` | 7 | head | `view.security` | `security.vulns` | `findings.ranked_input` |

## Artefakt-Typen

- `security.vulns` → `app.domain.models.analysis.VulnTable`
- `metrics/analyze.security.deps` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.security.deps` → `app.domain.models.findings.FindingList`
- `metrics/analyze.security.sast` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.security.sast` → `app.domain.models.findings.FindingList`
- `metrics/analyze.security.secrets` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.security.secrets` → `app.domain.models.findings.FindingList`
- `metrics/analyze.security.config` → `app.domain.models.metrics.MetricTable`
- `findings/analyze.security.config` → `app.domain.models.findings.FindingList`
- `view.security` → `app.domain.models.views.SecurityView`

## Entwicklung

- Tests: `tests/unit/be-18/`, `tests/integration/be-18/`, erwartete Ergebnisse unter `tests/fixtures/expected/be-18/`.
- Inputs aus Fixtures: `from tests.support import fixture_inputs` → `fixture_inputs("layered-java", keys=[...])`.
- Findings ausschließlich über `ctx.findings.for_step(self)` (Regeln in `rules/catalog/`, Status `draft` → von dir zu verfeinern).
- Dokumentation: `docs/modules/be-18.md`.
