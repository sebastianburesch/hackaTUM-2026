# OPS-01 · Benchmark, Precompute, Performance, Self-Analyse

- **Werkzeug:** `tools/benchmark/cli.py` mit den Unterbefehlen `benchmark`, `precompute` und `self-analyze`.
  - Aufruf über `make benchmark|precompute|self-analyze`, optional mit `ARGS="…"`.
  - Läuft in-process mit demselben Backend, denselben Worker-Handlern und derselben HTTP-API wie der Stack.
  - Ohne `DATABASE_URL` liegen die Metadaten im Speicher, mit den Stack-Variablen landen die Ergebnisse in der Demo-DB.
- **Benchmark-Kalibrierung** (`calibrate.py`, rein ohne Backend-Importe, getestet):
  - **Korpus:** `benchmark/repos.yaml` mit 24 Java- und 22 TypeScript-Repos in den Größenklassen S/M/L.
  - **Profil `benchmark`:** Kopie von `pipeline.yaml` ohne Timeline und Drift, nur der HEAD-Snapshot, `llm_provider=none`, `OFFLINE_MODE`.
  - **Risikogrenzen pro Funktion** (CCN, Funktionslänge) nach `alves2010`: LOC-gewichtete 70/80/90-%-Quantile, jedes System mit Gewicht 1.
  - **Profil-Bewertung** nach `alves2011` in vereinfachter Form [VERIFIZIEREN]: System-Quantile 5/35/65/95 %.
  - **Sub-Ratings** aus `rules/grading/*.yaml`: neue Stützpunkte, sodass 5/30/30/30/5 % der Systeme je Band landen. Die Richtung kommt aus den vorhandenen Stützpunkten.
  - **Mindestens 10 Systeme** je Metrik, sonst bleibt der Heuristik-Startwert stehen (Grund unter `skipped`).
  - **Verteilungen** je Metrik und Dimension liegen bei, damit „besser als X %“ berechnet werden kann.
  - **Ausgabe:** `backend/rules/grading/calibration.json`, deterministisch je Korpus-SHAs und Config-Hash (`calibration_id = bench-<hash>`).
- **Precompute** (`benchmark/precompute.yaml`): Artemis, Keycloak, ThingsBoard. Je Repo:
  - Analyse, Robustheitsprüfung (Top-10-Jaccard, Report-Hash), Preset „Vor/nach KI (März 2025)“ über die API.
  - Exporte PPTX, SARIF, HTML und PDF.
  - Folgeanalyse des Eltern-Commits mit warmem Cache.
  - Prüfung der Kriterien: ≥ 300k LOC laut `metrics.loc`/scc und ≥ 2 Jahre laut `history.commits`.
  - `make precompute` schlägt fehl, wenn ein Kriterium oder Jaccard 1,0 verfehlt wird.
- **Precompute im Stack** (die Worker-Tools sind nur im Image):
  ```sh
  docker compose run --rm -e PYTHONPATH=/app -v ./tools:/tools:ro -v ./benchmark:/benchmark \
    worker python /tools/benchmark/cli.py precompute
  ```
- **Performance:** `benchmark/performance.md` wird aus `step_runs.duration_ms` erzeugt.
  - Inhalt: Summe, Läufe und Cache-Treffer je Schritt, Wanduhr der Erst- und Folgeanalyse.
  - Budgets aus `precompute.yaml` (`budgets_s`, Startwerte `heuristic:ops-01`).
  - Rohdaten liegen in `benchmark/results/<name>.json`.
- **Self-Analyse** (`make self-analyze`): analysiert dieses Repo lokal mit SARIF-Export, Robustheitsprüfung und Folgeanalyse.
  - Schlägt fehl bei `ARCH-*`-Findings (Abnahme 33).
- **Tests:** `python -m unittest discover tools/benchmark` deckt die reinen Teile ab.
  - Mit Backend-Umgebung kommt der End-to-End-Lauf des Harness auf `layered-java` hinzu: `cd backend && uv run python -m unittest discover -s ../tools/benchmark`.
- **CCR-0140:**
  - BE-21 soll `calibration.json` lesen (Stützpunkte, Risikogrenzen, `benchmark_percentile`).
  - Die Makefile-Ziele sind ersetzt.
  - `docs/performance.md` soll in den Besitz von OPS-01; bis dahin liegt der Bericht unter `benchmark/performance.md`.

## Ergebnisse (2026-11-28)

- **Self-Analyse** (`3148734`, 63.807 LOC):
  - Erstanalyse 1,6 min, Folgeanalyse 0,7 min.
  - Top-10-Jaccard 1,0, Report-Hash gleich, alle Budgets eingehalten.
  - Teuerste Schritte: `parse.universal` (be-02, 22 s), `parse.complexity` (be-02, 12 s).
- **Abnahme 33 nicht erfüllt:** Die Self-Analyse liefert 10 `ARCH-*`-Findings. Sie gehen an die Eigentümer: Backbone bzw. BE-10/BE-12-Regeln.
  - **ARCH-009** (Datenmodell in der API): `api/routers/{analyses,operations,projects}.py`.
  - **ARCH-005** (Hub): `contracts/artifacts.py`, `tests/support.py`. Für ein Registry-Modul ist das erwartbar; Kandidat für eine Ausnahme in der Regel.
  - **ARCH-006** (Zone of Pain): `adapters/datasources/{codecov,snapshots}.py`.
  - **ARCH-008** (falsches Modul): `contracts/stages.py`, `vscode-extension/test/core.test.ts`. Letzteres ist ein Testordner; Kandidat für einen False Positive.
- **Weitere Beobachtungen:**
  - Die Findings-API liefert 263 Findings. Die Abnahme verlangt ≤ 100 *gruppierte* Findings im Report; zu prüfen bei BE-24.
  - `history_years` ist 0,0, weil das Repo erst wenige Tage alt ist.
- **Noch nicht gelaufen** (bewusst zurückgestellt, für die Demo nicht nötig; ein Probelauf mit 2 Repos wurde nach über 15 min abgebrochen):
  - `make benchmark` über den ganzen Korpus (Stunden, Netz).
  - `make precompute` auf Artemis/Keycloak/ThingsBoard (braucht das Worker-Image mit allen Tools).
  - Die UX-Tests (Abschnitt 30) brauchen echte Teilnehmer.
