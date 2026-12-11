Vorschlag zur Ordner-Struktur des Servers:
companion/
├── config/
├── docs/
├── data/
│   ├── memory/
│   ├── events/
│   └── objects/
├── logs/
├── runtime/
├── scripts/
├── src/
│   └── companion/
│       ├── core/
│       ├── perception/
│       ├── voice/
│       ├── memory/
│       ├── actions/
│       └── device/
└── tests/

Der Testaufbau für einen kubernetischen Betrieb sind 2 Smartphones "OnePlus Nord2 5G 12 GB RAM" mit eingerichtetem termux. Der zentrale Knoten hat zusätzlich termux:Boot und Debian installiert.

COMPANION – Projektbeschreibung

V1.0 · Neuentwicklung · modular/Local First/hybrid · Python · Ubuntu Linux · Claude Code

1. Ziel

Multimodaler proaktiver Assistent: Umgebung, Personen/Objekte/Räume/Tätigkeiten/Zusammenhänge erkennen, Situationsmodell und Ereignisverlauf führen. Funktionen: Sprache verstehen/sprechen; Benutzer visuell verfolgen; Position/Haltung/Bewegung 3D bestimmen; Tätigkeiten deuten; Räume, Objekte, Aufbewahrung und Veränderungen erfassen; Kurz-/Langzeitgedächtnis; Gespräche initiieren; Vorschläge/Absichten entwickeln; freigegebene Aktionen/Aktoren steuern. Modular erweiterbar.

2. Persönlichkeit

Konfigurierbare, kombinierbare Rollen: Begleiter (neugierig, kommunikativ, interessiert), Assistent (sachlich, zurückhaltend, lösungsorientiert, hilfsbereit), eigenständig (Themen beginnen, Meinungen äußern, Interesse zeigen, spontan reagieren). Beispiele: nachfragen, bei Konzentration schweigen, bei Problemen helfen, frühere Ereignisse aufgreifen. Eigene Parameter (nicht nur Systemprompt): Stil, Initiative, Neugier, Humor, Zurückhaltung, Gesprächsverhalten.

3. Autonomie/Berechtigungen

A – ohne Freigabe: beobachten, Tätigkeiten erkennen, Gespräche beginnen/fragen/kommentieren, regelkonform speichern.
B – vorab freigegeben: selbstständige Aktor-/Bewegungssteuerung, wiederkehrende Aufgaben/bekannte Abläufe; Freigabe nur je definierter Aktion, Aktortyp oder Aufgabenbereich.
C – neue Möglichkeiten: Ziele/Aufgaben planen, Automatisierungen vorschlagen, Möglichkeiten erkennen, Abläufe verbessern; erst vorstellen, Umsetzung nur mit ausdrücklicher Freigabe. Keine automatische Berechtigungserweiterung.

4. Hardware

- Kamera: fest montierte RGB-D (bevorzugt Orbbec Gemini 2); synchrones RGB/Tiefenbild, Intrinsik, metrische Tiefe, 3D-Punktwolken, USB 3; austauschbarer Treiber.
- Mikrofon: Mehrkanal-Array: Sprache, Geräuschunterdrückung, Richtungsbestimmung, spätere Sprecheridentifikation.
- Rechner: zentraler Linux-Rechner, Mehrkern-CPU, 64–128 GB RAM, NVIDIA-GPU ≥16 GB (bevorzugt 24–32 GB) VRAM, NVMe, USB 3+; GPU-unabhängige Software.

5. Architektur

Eigenständige, unabhängig start-/testbare Module; Schnittstellen dokumentieren.

5.1 Perception: Camera Driver, Depth Processing, Person Detection, Pose Estimation, Object Detection/Tracking, Activity Recognition, Audio-/Speech-/Speaker Recognition; strukturierte Daten.

5.2 Spatial Intelligence: 3D-Koordinaten/Beziehungen von Raum, Körpern, Objekten; Ablageorte, Möbel, Schränke/Fächer erkennen; Objekte zuordnen, Änderungen verfolgen; semantischer Graph (Werkstatt–Werkzeugschrank–Fach 2–Akkuschrauber/enthält). Ablage-/Schrank-/Entnahmefragen beantworten. Beobachtet/vermutet/unbekannt unterscheiden; Ort nur bei beobachteter/bestätigter Einlagerung als sicher. Einzelkamera-Grenzen (Verdeckung/Sichtfeld) modellieren.

5.3 World Model: Personen/Räume/Objekte, Positionen/Haltungen/Tätigkeiten, Ereignisse/Beziehungen, Zeit/Konfidenz; Gegenwart und Historie trennen.

5.4 Memory Manager: Live State (aktuell), Episodic Memory (Ereignisse), Semantic Memory (dauerhafte Infos, Gewohnheiten, Vorlieben, Zusammenhänge); nachvollziehbar und korrigierbar.

5.5 Companion Agent: zentrale Dialog-/Entscheidungsinstanz für Sprache, Kontext, Persönlichkeit, Planung, Situationsdeutung, Vorschläge, freigegebene Aktionen.

5.6 Proactive Behavior Engine: eigener Dienst bewertet Veränderung, Relevanz, Interaktions-/Unterbrechungsbedarf, Freigaben und Kontaktabstand; darf untätig bleiben. LLM nicht je Sensorereignis.

5.7 Actuation Layer: ROS 2-Aufträge validieren/ausführen, Status/Fortschritt/Fehler melden, abbrechen; unabhängiger Safety Controller prüft jede Aktion.

6. Technologie-Kandidaten

- Basis: Ubuntu 24.04 LTS, Python, ROS 2 Jazzy.
- Kamera/Bild/Pose: Orbbec SDK 2/ROS-2-Wrapper, OpenCV, MediaPipe Pose Landmarker.
- Objekte: austauschbare Detection-/Tracking-Backends; eigenes zeitliches Activity-ML-Modell.
- Sprache: faster-whisper (STT), Silero VAD, Piper oder austauschbarer TTS-Dienst.
- KI: Ollama oder vLLM; Qwen3-VL (Vision-Language-Kandidat), Qwen3 Instruct (Dialog-Kandidat).
- Speicher: PostgreSQL, pgvector, Redis (Kurzzeit).
- Schnittstellen/Visualisierung: FastAPI, Web-Dashboard.
- Betrieb: Docker Compose, Prometheus/Grafana.

Lizenz, Hardwarebedarf, Kompatibilität prüfen; proprietäre Abhängigkeiten nur begründet/dokumentiert integrieren.

7. Kommunikation

ROS 2: Sensor-/Positions-/Trackingdaten, Zustandsänderungen, Aktionsaufträge/-rückmeldungen. FastAPI: Verwaltung, Konfiguration, Integrationen, Dashboard. Datenbanken: Persistenz. Nachrichten: Zeitstempel, Quelle, Schema-Version, Inhalt, ggf. Konfidenz.

8. Datenschutz/Sicherheit

Local First: Rohvideo/-audio nicht dauerhaft speichern; lokal verarbeiten; Cloud bedarfsgesteuert/abschaltbar, keine dauerhafte Übertragung. Sensor-/Ereignisdaten löschbar; Aufnahme erkennbar; Kamera/Mikrofon abschaltbar. Fehlerhafte Sensorwerte dürfen keine unkontrollierten Aktionen auslösen. Aktorsicherheit unabhängig von LLM, möglichst Hauptrechner.

9. Claude-Code-Regeln

1. Vorher Dateien/Struktur prüfen; vor großen Architekturentscheidungen planen.
2. Unnötige Frameworks/Abhängigkeiten und monolithische Python-Dateien vermeiden; Schnittstellen dokumentieren.
3. Externe Konfiguration; keine Zugangsdaten/API-Schlüssel im Code.
4. Modultests, Logging, Fehlerbehandlung verpflichtend.
5. Hardware per Mock testen; Annahmen prüfen.
6. Systemkonfiguration nur nach Erklärung ändern.
7. Je Meilenstein getesteten, dokumentierten Stand herstellen.
8. Folge-Meilensteine nicht zulasten aktueller Stabilität vorziehen.
9. Bei Unklarheit nachfragen; keine wesentlichen Eigenentscheidungen.

10. Meilensteine

M0 – Umgebung: OS, Python, ROS 2, Docker/Compose; Git/Grundstruktur, Logging, Konfiguration, CI/Tests; Entscheidungen dokumentieren. Ergebnis: reproduzierbarer Start ohne Sensorhardware.

M1 – Sensorik: RGB-D, RGB-/Depth-Sync, metrische Tiefe, Kalibrierung, Punktwolken; Personenerkennung/Pose, Landmarken+Tiefe, Koordinatentransformation; Mikrofon, Pegel/Sprachaktivität, lokale Transkription, Dashboard. Ergebnis: visuelle Umgebung, 3D-Personenposition/-haltung, lokale Sprache; keine autonomen Aktoren/proaktiven Dialoge.

M2 – Raum/Objektgedächtnis: Objekterkennung/-tracking, Raum-/Möbel-/Schrank-/Fachmodell, Objekt-Möbel-Zuordnung, Ablage-Tracking, Szenengraph, Objektgedächtnis, Bewegungszeitverlauf. Ergebnis: Gegenstände verfolgen, Ablagen speichern.

M3 – Tätigkeiten/Situationen: Activity Recognition, Bewegungssequenzen/-wechsel, Audio-/Video-Fusion, World Model, Situation Manager, Episodic Memory. Ergebnis: Situationen verstehen.

M4 – Dialog: Dialogmodell, TTS, Gesprächskontext, Speaker Recognition, Persönlichkeit, Langzeitgedächtnis, Kontextdialog. Ergebnis: persönlicher Kontextassistent.

M5 – Proaktivität: Behavior Engine, Relevanz/Salience Score, Unterbrechungsregeln, Cooldowns, Initiative, Anti-Wiederholung. Ergebnis: passende Gespräche initiieren.

M6 – Aktoren: ROS-2-Actions, Aktoradapter/Hardwarecontroller, Sicherheitsprüfung/Freigaben, Feedback/Zustand, Abbruch. Ergebnis: freigegebene Aktionen ausführen.

M7 – Aufgabenplanung: Zielplanung/-zerlegung, Aktionsvorschläge, Berechtigungen/Freigabe, Langzeitverfolgung. Ergebnis: Ideen nach Zustimmung umsetzen.

11. Dokumentation

Pflegen: README.md (Übersicht/Installation), CLAUDE.md (Claude-Regeln), ARCHITECTURE.md, ROADMAP.md, DECISIONS.md, HARDWARE.md, API.md, SECURITY.md, TESTING.md, CHANGELOG.md (Änderungen je Stand).

12. Abnahme

Abschlusskriterien: Funktionen implementiert; automatisierte Tests und manuelle Prüfung erfolgreich; Doku aktualisiert, Grenzen dokumentiert, keine unkontrollierten Modul-Nebenwirkungen. Je Übergang: Abschlussbericht/offene Punkte.

Wichtig: Meilensteine sind Ziele, keine Sofort-Gesamtimplementierung. M1 und jeder Folge-Meilenstein müssen vor dem nächsten vollständig, stabil und geprüft sein.

Es stehen folgende Geräte zur Verfügung:
- 3x OnePlus Nord2 5G (1x ohne touch aber mit Anzeige, 1x ohne Display at all)
- 2x OnePlus 3T (ohne Display at all)
- 1x Tower mit lower midrange Grafikkarte (keine explizite KI Beschleunigung)
Für die Geräte ohne Display muss also vermutlich über die USB Schnittstelle ein komplett neues System aufgesetzt werden - bspw Debian Server.

---

Arbeitsstand im Repository (gepflegt von Claude Code)

- Paket `companion` liegt unter `src/companion/`, Tests unter `tests/`, Doku unter `docs/` (README.md, CLAUDE.md, CHANGELOG.md im Root).
- Vor jedem Commit: `pytest` und `ruff check . && ruff format --check .` (Installation: `pip install -e ".[dev]"`; unter Termux `pkg install ruff` + `pip install pytest` + `pip install -e .`).
- Getroffene Entscheidungen stehen in `docs/DECISIONS.md`, der Meilensteinstand in `docs/ROADMAP.md`, Abschlussberichte in `docs/reports/`.
- Kern zur Laufzeit nur Python-Standardbibliothek (≥ 3.11), damit er unter Termux läuft; Sensormodule dürfen Fremdpakete als Extras nutzen und laufen in Debian-proot (D7). Neue Abhängigkeiten nur begründet in DECISIONS.md.
