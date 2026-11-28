# Aufgabenverteilung Teil II – drei Agenten

Der Backbone (Teil I, B0–B5) ist fertig und eingefroren. Ihr implementiert jetzt die Module aus **Teil II** von
`IMPLEMENTATION_GUIDE_V2.md`. Basis-Branch: `dev/full-implementation`.

## Für alle Agenten verbindlich

1. **Lesen, bevor ihr Code schreibt:** Guide Abschnitt 0.4 (Regeln), euren Steckbrief in Teil II,
   `docs/modules/README.md` (wo was andockt) und eure Einträge in `docs/ownership.yaml`.
2. **Nur eigene Dateien ändern** (siehe `docs/ownership.yaml`). Ein Vertrag (Modell, Artefakt-Key, Endpunkt, Schema,
   UI-Kit, Tokens) reicht nicht? → `docs/contracts/CCR-NNNN-<titel>.md` anlegen und mit lokalem Adapter
   weiterarbeiten. **Backbone-Code nicht selbst ändern.**
3. **Ein Branch pro Modul:** `mod/<modul-id>` (z. B. `mod/be-14`) von `dev/full-implementation`; die CI prüft dort den
   Dateibesitz. Kleine Conventional Commits.
4. **Gegen Fixtures entwickeln**, nicht gegen andere Module: `backend/tests/fixtures/artifacts/`,
   `frontend/src/mocks/fixtures/`. Euer Schritt ersetzt seinen Stub automatisch.
5. **Fertig heißt (schlanker Modus, Guide 0.5):** Funktion der Steckbrief-Abnahme steht, pro Schritt **ein** gezielter
   Test gegen ein Fixture, `make check` grün (Canary nur zusätzlich, wenn ihr einen Tool-Adapter hinzufügt:
   `make canary`). Keine Coverage-Ziele, Golden-Dateien optional, keine E2E-Tests pro Modul.
   `docs/modules/<id>.md` als kurze Stichpunktliste; ADR nur für modulübergreifende Entscheidungen,
   Heuristiken sonst als Code-Kommentar bzw. `source: heuristic:<id>`.
6. **Reihenfolge** nach Guide 31.1: Priorität 1 vor 2 vor 3 …; erst die Module, die andere als Input brauchen.

## Agent 1 – Analyse-Fundament (Backend)

Erzeugt die Inputs fast aller anderen Module – **zuerst starten, zuerst liefern**.

| Priorität | Module |
|---|---|
| 1 | BE-01 Repository & Historie · BE-02 Universelle Analyse · BE-03 Java · BE-04 TypeScript/JS · BE-09 Modell & Module |
| 2 | BE-10 Architektur · BE-11 Struktur |
| 3 | BE-12 Design · BE-13 Komplexität & Duplikation |
| 4 | BE-05 Python · BE-06 Go · BE-07 Kotlin · BE-08 Abhängigkeiten |

Meilenstein: Durchstich I1 – auf `layered-java` erscheint der Zyklus (ARCH-001) aus **echten** Producern.

## Agent 2 – Bewertung, Zeit, Sicherheit, Exporte (Backend)

| Priorität | Module |
|---|---|
| 2 | BE-14 Evolution · BE-20 Visualisierung · BE-21 Bewertung · BE-24 Explain & Report |
| 3 | BE-15 Wissen & Team · BE-16 Qualität · BE-17 Tests · BE-18 Security · BE-19 Verträge & Datenfluss · BE-22 Simulation · BE-25 Timeline & Drift |
| 4 | BE-23 LLM-Schicht · BE-26 Vergleich · BE-27 System · EX-01 PowerPoint · EX-02 SARIF · EX-03 Bericht |

Bis Agent 1 liefert, alle Inputs aus den Fixture-Artefakten. Tools nur über `backend/tools/<id>.dockerfile-fragment`
(gepinnt + SHA256), dann `make dockerfile`.

## Agent 3 – Frontend, VS Code, Betrieb

| Priorität | Module |
|---|---|
| 2 | FE-01 Projekte & Lauf · FE-02 Übersicht & Tour · FE-03 Architektur · FE-12 Drawer, Code & IDE |
| 3 | FE-04 Hotspots · FE-05 Qualität · FE-06 Security · FE-07 Team · FE-08 Verlauf · FE-09 Plan & Simulator · FE-10 Vergleich · FE-11 Methodik & Admin |
| 4 | FE-13 Suche · FE-14 Datenfluss & Wirkung · FE-15 Systemsicht · FE-16 SQL-Konsole · EX-04 VS-Code-Extension |
| 5 | OPS-01 Benchmark, Precompute, Performance (erst wenn Agent 1 und 2 geliefert haben) |

Arbeitet mit `npm run dev:mock` gegen die MSW-Fixtures. Die Platzhalter- und Minimalseiten aus dem Backbone dürft ihr
in euren Feature-Ordnern ersetzen. Nur UI-Kit (`src/ui`), Design-Tokens und i18n-Keys aus `src/locales/*/<feature>.json`
nutzen – keine festen Farben oder Texte. Gemeinsame Komponenten fehlen? → CCR.

## Integration

Nach jedem fertigen Modul: Merge von `mod/<id>` nach `dev/full-implementation`, `make fixtures` und
`make fixtures-frontend`, kurzer Eintrag in `docs/integration-log.md`. Weicht ein Consumer danach ab, klären die
beteiligten Agenten im Log, ob der Fehler im Producer, im Consumer oder im Fixture liegt.
