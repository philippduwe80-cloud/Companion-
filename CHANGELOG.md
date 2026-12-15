# Changelog

Format angelehnt an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/).

## [Unveröffentlicht] – M1b

### M1b.1 – Gerüst mit Mock (2026-12-15)
- Entscheidungen D17–D22: ROS 2 erst mit M6; Tower zunächst Worker,
  Server-Umzug als M1b.9; ein Companion-Prozess je Gerät mit Teilprozess je
  Kamera und für das Mikrofonarray; Raumkoordinaten mit zeitgestempelter
  Kameralage; Uhrzeitabgleich; Mehrkamera-Vorbereitung. ROADMAP: M1b.1–M1b.9.
- Konfiguration `[[cameras]]`: Kennung, Rolle `main`/`sub`, Art, Bildwinkel,
  Lage (`position`, `orientation`, `pose_since`), Quelle je Kamera;
  `[server] max_clock_offset`. Vorlage `config/tower.toml`.
- Kamerakennung `camera` in `vision.person`/`vision.pose`; neues
  Sensorereignis `camera.info` (Worker sendet es nach jeder Anmeldung).
- `companion.spatial`: `CameraTransform`/`TransformStore` (Lage ab
  Zeitpunkt, Kamera ↔ Raum), Server-Modul `fusion` → `spatial.person`,
  `spatial.presence` in Raumkoordinaten und Server-Zeit (Durchreichen).
- Uhrzeitabgleich über Heartbeats (`received_at`, `clock`), Prüfung im
  Server, Ereignis `clock.offset`.
- RGB-D-Mock (`mock-rgbd`): synchrones Farb-/Tiefenbild mit Intrinsik,
  bewegte Person, Mock-Pose; Position aus der Tiefe in der Bild-Kette.
- Worker startet einen Bild-Dienst je Kamera; ohne `[[cameras]]`
  unverändert wie M1a.

## [0.2.0] – 2026-12-13 – Meilenstein M1a

### M1.8 – Abnahme M1a (2026-12-13)
- M1a auf nord2-01/-02 abgenommen (TESTING.md „Abnahme M1a“, alle Schritte bestanden).
- Abschlussbericht `docs/reports/M1a.md`.
- TESTING.md: Abschnitt „Abnahme M1a“ – Gesamtdurchlauf mit allen Diensten,
  Autostart, Ausfälle (Kamera-App, Server, Worker, WLAN), Schalter,
  Dauerlauf 1 h, keine Rohdaten.
- D16: Absicherung des Gerätenetzes erst vor den Aktoren (M6);
  SECURITY.md entsprechend.
- HARDWARE.md: Testaufbau auf Stand M1a.
- Kameraauflösung 1088×1088 (IP Webcam, Kalibrierung): `[vision] width = 1088`
  in `config/nord2-02.toml`, Doku angepasst.
- Version 0.2.0.

### M1.7 abgeschlossen (2026-12-13)
- Schalter auf nord2-01 und nord2-02 geprüft (TESTING.md Schritte 1–7).

### Hinzugefügt (M1.7)
- Datenschutz-Schalter für Kamera und Mikrofon (D15): `companion privacy
  [camera|microphone|all] [on|off]` auf dem Server, Knöpfe im Dashboard
  (nur mit Token, `POST /api/privacy`), Zustand in `runtime/privacy.json`
  (übersteht Neustarts, unlesbar = alles aus).
- Server-Modul `privacy`, Aufgabe `privacy.set` an Worker (Worker merkt
  sich den Stand), Ereignis `privacy.changed`; `TaskManager.assign`.
- Mikrofon aus: `parec` beendet, `module-sles-source` entladen; Kamera aus:
  Bild-Dienst beendet (`SwitchedBridge`).
- Dashboard: Karte „Aufnahme“ mit Zustand je Sensor; Rückweg Dashboard →
  Server über stdout (Erweiterung von D14).

### M1.6 abgeschlossen (2026-12-13)
- Dashboard auf nord2-01 geprüft (TESTING.md Schritte 1–6), D14 bestätigt.

### Hinzugefügt (M1.6)
- Browser-Dashboard (`python -m companion.dashboard`, FastAPI, Extra
  `dashboard`): Knoten, Module, Sensoren mit Aufnahmeanzeige, Pegel,
  Sprachaktivität, Transkripte, Personenzahl, Pose als Strichfigur; Live
  per Server-Sent Events, optionales Token, Demo-Modus.
- Modul `dashboard` im Server startet es in Debian-proot und speist es über
  stdin (`[dashboard]` in der Konfiguration, D14);
  `ProcessEventBridge` kann dafür in stdin schreiben (`feed`).
- `scripts/proot/setup-dashboard.sh`.

### M1.5 abgeschlossen (2026-12-12)
- nord2-02 kalibriert, Abstandsprüfung erfolgreich (TESTING.md).

### Hinzugefügt (M1.5)
- Kameramodell `perception/camera_model.py` (Pixel → Sehstrahl, Tiefe →
  Raumpunkt, Verzerrung wie OpenCV, nur Standardbibliothek).
- Schachbrett-Vorlage (`python -m companion.perception.board`) und
  Kalibrierung mit Abstandsprüfung (`python -m companion.perception.calibrate`).

### M1.4 abgeschlossen (2026-12-12)
- Auf nord2-02 geprüft (TESTING.md Schritte 1–4). Worker-Stopp bricht
  einen laufenden Verbindungsaufbau sofort ab; klare Meldung bei belegtem
  Server-Port.

### Hinzugefügt (M1.4)
- Bild-Dienst `python -m companion.perception` (Pose-Erkennung als Prozess,
  Sensordaten als JSON-Zeilen) und Weiterleitung durch den Worker
  (`device/bridge.py`, `[vision]` in der Konfiguration, D12).
- MediaPipe-Pose und Bild-Kette von `bench` nach `perception/pose.py` und
  `perception/pipeline.py`.

### M1.3 abgeschlossen (2026-12-12)
- Audio-Dienst auf nord2-01 geprüft (TESTING.md).

### Hinzugefügt (M1.3)
- Audio-Dienst `VoiceModule` im Server (`[voice] enabled = true`): Pegel,
  Sprachaktivität, Transkript (whisper-server) als Sensordaten auf dem Bus;
  lädt die Mikrofonquelle neu, wenn Android sie stummschaltet.
- VAD, whisper-Anbindung und Pegel aus `bench/listen.py` nach
  `voice/vad.py`, `voice/whisper.py`, `voice/levels.py`.
- Observer protokolliert häufige Sensordaten (`audio.level`, Pose) nur auf
  DEBUG. Mock-Quellen `silence`/`tone` laufen im Echtzeittakt.

### Hinzugefügt (M1.2)
- Quellen-Schnittstelle `companion.voice.sources` (PulseAudio, Befehl, WAV,
  Mocks) und `companion.perception.sources` (Stream mit automatischer
  Neuverbindung, Videodatei, Foto, Mocks), dokumentiert in API.md §3a.
- `bench listen --source …` und `bench pose` nutzen die neuen Quellen.

### M1.1 abgeschlossen (2026-12-11)
- Messbericht docs/reports/M1.1-messungen.md; Nord2 reichen für M1a.
- `setup-audio.sh` lädt die Mikrofonquelle zuverlässig, setzt sie als
  Standard und verhindert den Ruhezustand.

### Hinzugefügt (M1.0)
- Sensorschema v1 für `sensor.state`, `audio.level`, `audio.vad`,
  `speech.transcript`, `vision.person`, `vision.pose`
  (`core/sensor_schema.py`, `perception/schema.py`, `voice/schema.py`);
  der Server weist ungültige Sensordaten mit `error` ab.
- Messskripte `python -m companion.bench {info,thermal,mic,stt,pose}` für M1.1
  und Referenztext `docs/bench/referenztext-de.txt`.
- Einrichtungsskripte `scripts/termux/setup-audio.sh`,
  `scripts/termux/build-whisper-cpp.sh`, `scripts/proot/setup-sensors.sh`.
- Extras `perception` und `voice` in `pyproject.toml`.
- `bench pose --protocol` (Protokoll je Bild als JSONL) und
  `--snapshot-every N` (jedes N-te Bild mit Skelett als JPEG, nur Test).
- `bench listen`: Live-Spracherkennung Mikrofon → Energie-VAD →
  whisper.cpp-Server (Modell bleibt geladen) mit Rechenzeit, RTF, Latenz,
  Rückstau und WER; `build-whisper-cpp.sh` baut zusätzlich `whisper-server`.
  Audio-Messungen 2–4 in TESTING.md nutzen jetzt diese Live-Kette.
- D11: Spracherkennung mit whisper.cpp small-q8_0 als `whisper-server`;
  Standardmodell von `bench listen` und `build-whisper-cpp.sh`.
- `bench listen` schneller: Encoder-Kontext passend zur Äußerungslänge
  (`audio_ctx`), Rückstau wird zusammengefasst, Geräuschtexte unterdrückt
  (`-sns`); Vergleichsschalter `--full-ctx`, `--no-coalesce`.
- Nur ein Checkout: Debian-proot nutzt den Termux-Checkout mit,
  `setup-sensors.sh` legt `~/Companion` in Debian als Verweis an. Audio wird
  auf nord2-01 gemessen, die Videoauswertung auf nord2-02 selbst (Debian dort
  nachinstallieren, Kamera lokal über 127.0.0.1).
- Entscheidungen D7–D10, M1-Teilschritte in ROADMAP, Sensordaten in API.md,
  Messanleitung in TESTING.md, Rollen und M1b-Kandidaten in HARDWARE.md.

### M0-Abnahme (2026-12-08)
- Manuelle Prüfung auf nord2-01/-02 erfolgreich, Abschlussbericht
  docs/reports/M0.md aktualisiert; M0 abgeschlossen.
- Doku: Unter Termux `pkg install ruff` statt `pip install -e ".[dev]"`.
- CI testet zusätzlich Python 3.14 (Stand unter Termux).
- Test `test_worker_detects_unresponsive_server` wartet auf die
  Registrierung statt auf die TCP-Verbindung (gelegentlicher Fehlschlag).

### Geändert
- Termux:Boot-Betrieb: `logs/boot.log` enthält nur noch Start-, Neustart- und
  Absturzmeldungen von `run-forever.sh` (mit Zeitstempel). Die App loggt dort
  nur in die rotierende Datei `logs/companion-<id>.log` (D6).
- Konsolen-Logging geht auf stdout statt stderr.
- `logs/supervisor.log` entfällt; die Neustartmeldungen stehen in `boot.log`.

### Behoben
- Termux:Boot-Start scheiterte mit „nohup: failed to run command
  …/run-forever.sh: No such file or directory“: Ohne termux-exec kann der
  Shebang `#!/usr/bin/env sh` nicht aufgelöst werden. Boot-Skript und
  `run-forever.sh` rufen die Skripte jetzt über `sh` auf.

### Hinzugefügt
- `[logging] stdout`, `max_bytes`, `backup_count` in der Konfiguration;
  Umgebungsvariable `COMPANION_LOG_STDOUT`.
- Prüfung: `max_bytes > 0`, `backup_count >= 1`, nicht beide Ausgaben aus.
- Tests `tests/test_logging.py`.

## [0.1.0] – 2026-12-07 – Meilenstein M0

### Hinzugefügt
- Ein installierbares Paket `companion` (src-Layout, `pyproject.toml`) mit CLI
  `companion {status,server,worker,run}`.
- Netzwerkprotokoll v1 (JSON-Zeilen mit `type`, `schema_version`, `source`,
  `timestamp`, `message_id`, `payload`), dokumentiert in docs/API.md.
- Worker: automatischer Reconnect mit exponentiellem Backoff und Zufallsanteil,
  Connect- und Lese-Timeouts, Erkennung halb offener Verbindungen.
- Server: Heartbeat-Timeout, `heartbeat_ack`, Ersetzen veralteter Verbindungen
  bei Neuanmeldung, TCP-Keepalive, Bus-Ereignisse `worker.connected/disconnected`.
- TOML-Konfiguration je Knoten mit Prüfung und Umgebungs-Overrides.
- Logging mit Konsole und rotierender Datei je Knoten.
- pytest-Suite (Einheit + Integration über localhost), ruff, GitHub Actions.
- Dockerfile und docker-compose.yml (Server + Worker ohne Hardware).
- Termux-Skripte inkl. Termux:Boot-Autostart und Neustart nach Absturz.
- Dokumentation nach CLAUDE.md §11.

### Behoben
- Server stürzte beim Konsolenbefehl `task` ab (`submit_task` fehlte).
- Verbindung brach ab, sobald ein Worker eine Aufgabe annahm (`handle_status` fehlte).
- Worker beendete sich bei jedem Verbindungsverlust statt neu zu verbinden.
- Neu verbundene Worker wurden abgewiesen, solange die alte Verbindung
  serverseitig noch offen war.
- Ein langsamer Event-Bus-Abonnent konnte den Herausgeber blockieren.
- Nicht abgefangene Ausnahmen beendeten Verbindungen.

### Entfernt
- `client/companion_sender.py` (altes Protokoll), doppelte `run_worker.py`,
  `run_network_receiver.py` und `test_network_sender.py` (nicht mehr lauffähig),
  Test-Skripte aus `server/scripts/` (ersetzt durch pytest).
