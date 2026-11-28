# Laufzeitanalyse – erster Stack-Lauf (OPS-01, 2026-11-28)

**Lauf:** `spring-projects/spring-petclinic` @ `6b2ad3e`. Docker-Stack mit 2 Workern, Postgres, `OFFLINE_MODE=false` und ohne LLM; Ergebnis Note C.

**Datenquelle:** `step_runs` der Analyse `1a8084d0…`. Sie enthält 1.272 Schrittläufe, davon 1.270 erfolgreich, 1 übersprungen und 1 fehlgeschlagen. Dazu kommen die Zeitstempel des Jobs und eine Gegenprobe des Klons im Worker.

## Gesamtbild

**Wanduhr: 1.020 s (17,0 min).** Davon liefen 665 s in erfassten Schritten. **355 s erfasst `step_runs` gar nicht.**

| Phase | Zeit (t+) | Dauer | Anteil |
|---|---|---:|---:|
| Mirror-Klon vor dem ersten Schritt (nicht erfasst) | 0–324 s | **324 s** | **32 %** |
| HEAD Phase A (`repository.fetch` … `model.ownership`) | 324–336 s | 12 s | 1 % |
| Blob-Prefetch für Phase B (nicht erfasst) | 336–354 s | 18 s | 2 % |
| Timeline: 29 Snapshots × ~15 s, seriell | 354–785 s | **431 s** | **42 %** |
| HEAD Stufen 2–7 (Analyse, Bewertung, Report) | 785–1.020 s | 235 s | 23 % |

**Nach Modul** (Summe der Schritte):

| Modul | Summe |
|---|---:|
| be-16 | 207 s |
| be-14 | 174 s |
| be-02 | 80 s |
| be-01 | 58 s |
| be-08 | 43 s |
| be-13 | 34 s |
| be-18 | 27 s |
| alle übrigen | < 10 s je Modul |

## Engpässe, nach Einsparung sortiert

### 1. Der Mirror klont alle GitHub-Pull-Request-Refs – −318 s (BE-01, `app/adapters/git/mirror.py`)

`git clone --mirror` übernimmt den Refspec `+refs/*:refs/*` und damit **2.574 `refs/pull/*`**.

| | mit PR-Refs (heute) | ohne PR-Refs (Gegenprobe) |
|---|---:|---:|
| Commits im Mirror | 17.621 | 1.103 |
| Größe | 860 MB | 12 MB |
| Dauer | 324 s | 6 s |

Die Gegenprobe war `git clone --bare` plus Tags im Worker-Container.

**Folgen über die Laufzeit hinaus:**
- Bei Artemis und anderen großen Repos mit vielen PRs droht das Limit `MAX_REPO_SIZE_GB=5`.
- Jedes `fetch --prune` holt die PR-Refs erneut.
- Die Phase erscheint nicht als Schritt, deshalb zeigt die UI 5 min lang keinen Fortschritt.

**Vorschlag:** Den Mirror mit `clone --bare` anlegen und `remote.origin.fetch` auf `+refs/heads/*:refs/heads/*` und `+refs/tags/*:refs/tags/*` setzen. `fetch` nutzt denselben Refspec. Den Klon zusätzlich als Fortschrittsereignis melden.

### 2. Die Linter laufen auf jedem Timeline-Snapshot – −188 s (BE-16)

| Schritt | Läufe | Summe | pro Lauf |
|---|---:|---:|---:|
| `analyze.lint.pmd` | 30 | 100 s | ~3,3 s |
| `analyze.lint.checkstyle` | 30 | 94 s | ~3,1 s |

Die Zeit geht vor allem in den JVM-Start. Für die Timeline genügt HEAD oder wenige Stützpunkte. Alternativ werden pro Snapshot nur geänderte Dateien gelintet.

### 3. `analyze.survival` braucht 147 s, 22 % aller Schrittzeit (BE-14)

`git blame` läuft pro Stichprobendatei (`sample_files: 400`) und pro Snapshot. Der Aufwand wächst mit Dateien × Snapshots × Historientiefe. Bei Artemis wird das der größte Einzelposten.

**Vorschlag:**
- Kleinere Stichprobe (z. B. 100), weniger Stützpunkte.
- Blame-Ergebnisse je (Blob, Pfad) cachen; unveränderte Blobs zwischen Snapshots brauchen kein neues Blame.

### 4. Werkzeuge über den ganzen Baum ohne inkrementellen Cache – ~180 s

Pro Snapshot läuft jedes Werkzeug neu über den kompletten Baum. Cache-Treffer gab es 0, obwohl sich zwischen benachbarten Snapshots nur wenige Dateien ändern.

| Schritt | Modul | Summe (30 Läufe) |
|---|---|---:|
| `parse.dependencies` | be-08 | 42 s |
| `parse.complexity` (lizard) | be-02 | 34 s |
| `analyze.duplication` (jscpd) | be-13 | 30 s |
| `repository.inventory` | be-01 | 28 s |
| `repository.profile` | be-01 | 27 s |
| `parse.loc` (scc) | be-02 | 24 s |
| `parse.universal` | be-02 | 23 s |

**Vorschlag:** Ergebnisse pro Blob-Hash cachen, so wie es der Blob-Cache schon für `parse.syntax` tut (4 s gesamt).

### 5. Die Snapshots laufen seriell auf einem Worker – Phase B halbiert bei 2 Workern (Backbone, `PipelineRunner`)

Die Snapshots sind unabhängig voneinander. Trotzdem rechnet ein Worker alle 29 nacheinander, während der zweite Worker untätig ist. Ein Fan-out gibt es nur für `parse_blobs`.

**Vorschlag:** Snapshot-Läufe als Kind-Jobs verteilen, nach demselben Muster wie `FanoutPrefetch`.

## Fehler, die im Lauf aufgefallen sind

- **`analyze.security.sast` fehlgeschlagen:**
  - Meldung: opengrep `couldn't launch child (exec): Permission denied`.
  - Ursache: Der Runner setzt `HOME` auf `/tmp/...`; opengrep entpackt sich dorthin, aber Docker mountet `tmpfs` standardmäßig mit `noexec`.
  - Folge: Es fehlen SAST-Findings.
  - Lösung: `tmpfs: ["/tmp:size=2g,exec"]` oder den beim Build vorbereiteten Cache unter `/home/reposcope/.cache` verwenden (BE-18 und Compose).
- **`analyze.change_amplification` übersprungen:**
  - Meldung: `missing input: model.modules`.
  - Der Schritt fragt die Module offenbar auf einer Ebene ab, auf der sie nicht vorliegen (BE-14).
- **Fortschrittsanzeige:**
  - Der Klon und der Blob-Prefetch sind keine Schritte. Die Liste zeigt „Stufe 3/7“, solange die Timeline läuft, weil sie nur HEAD verfolgt.
  - Die Run-Seite zeigte bis zum Jobende keinen Stepper; das ist lokal behoben (FE-01).

## Hochrechnung

| Maßnahme | Einsparung |
|---|---:|
| 1. Mirror ohne PR-Refs | −318 s |
| 2. Linter nur auf HEAD | −188 s |
| 3. Survival halbiert | −70 s |

Mit den Punkten 1 bis 3 sinkt die Wanduhr von 1.020 s auf **~440 s (7,3 min)**. Mit dem Snapshot-Fan-out (5) und inkrementellen Werkzeugen (4) sind bei 2 Workern ~4 min realistisch.

Für Artemis mit vermutlich etwa 10-mal mehr Code und Historie ist Punkt 1 Voraussetzung, damit das Größenlimit nicht greift. Die Punkte 3 und 5 entscheiden über das Ziel von unter 30 min (Abschnitt 31).
