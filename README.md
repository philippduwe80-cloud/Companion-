# Companion

Modularer, lokaler (Local First), proaktiver Assistent mit mehreren vernetzten
Geräten. Die vollständige Projektbeschreibung steht in [CLAUDE.md](CLAUDE.md),
der Fahrplan in [docs/ROADMAP.md](docs/ROADMAP.md).

**Stand:** M0 (Umgebung) fertig; M1a (Sensorik ohne Tiefe) bis M1.6:
Audio-Dienst (Pegel, Sprachaktivität, Transkription) auf nord2-01,
Bild-Dienst (Pose) auf nord2-02, Kalibrierung, Browser-Dashboard
(Anleitungen in [docs/TESTING.md](docs/TESTING.md)).

## Überblick

```
nord2-01 (Server)                       nord2-02 (Worker)
┌──────────────────────────┐   TCP     ┌──────────────────────┐
│ CompanionCore + Module   │  JSON-    │ WorkerAgent          │
│ EventBus                 │◄─Zeilen──►│  Reconnect, Heartbeat│
│ WorkerServer, Registry,  │  :8765    │  Aufgaben-Handler    │
│ TaskManager              │           └──────────────────────┘
└──────────────────────────┘
```

| Modul | Inhalt |
|---|---|
| `companion.core` | Event-Bus, Module und Supervisor, Worker-Registry, Aufgaben, Logging |
| `companion.device` | Netzwerkprotokoll, Transport, Server und Worker-Agent |
| `companion.modules` | Beispielmodule (Heartbeat, Observer) |
| `companion.perception`, `voice`, `memory`, `actions` | Platzhalter für M1 ff. |

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), Protokoll:
[docs/API.md](docs/API.md).

## Voraussetzungen

- Python ≥ 3.11, keine weiteren Laufzeitabhängigkeiten
- Für Entwicklung: `pytest`, `ruff` (`pip install -e ".[dev]"`; unter Termux
  `pkg install ruff`, `pip install pytest` und `pip install -e .`, siehe
  docs/TESTING.md)
- Optional: Docker mit Compose (Tower/Entwicklung)

## Schnellstart (Entwicklungsrechner)

```sh
pip install -e ".[dev]"
pytest                                   # alle Tests, ohne Hardware

# Terminal 1: Server
companion --config config/nord2-01.toml server --console
# Terminal 2: Worker gegen localhost
COMPANION_SERVER_HOST=127.0.0.1 companion --config config/nord2-02.toml worker
```

In der Server-Konsole: `workers`, `tasks`, `modules`,
`task worker_agent test`, `quit`.

Ohne Installation geht es auch mit `scripts/start.sh --config <datei>`.

## Installation auf den Nord2 (Termux)

```sh
pkg install git python
git clone https://github.com/philippduwe80-cloud/Companion-.git companion
cd companion
sh scripts/termux/setup.sh nord2-01      # bzw. nord2-02 auf dem Worker
scripts/run-forever.sh                   # manuell starten (Strg+C beendet)
```

`setup.sh` legt `config/local.toml` und den Termux:Boot-Autostart an
(`~/.termux/boot/companion`). Die App Termux:Boot muss einmal geöffnet worden
sein. Beenden: `scripts/stop.sh`.

Logs im Boot-Betrieb:

| Datei | Inhalt |
|---|---|
| `logs/boot.log` | nur Start-, Neustart- und Absturzmeldungen von `run-forever.sh` |
| `logs/companion-<id>.log` | App-Log, rotierend (`[logging] max_bytes`, `backup_count`) |

Der Boot-Start setzt `COMPANION_LOG_STDOUT=false`, damit App-Meldungen nicht
zusätzlich (und ohne Rotation) in `boot.log` landen. Vorlage des Boot-Skripts:
`scripts/termux/boot/companion` (läuft in Termux, nicht in Debian).

Die IP-Adresse des Servers steht in `config/local.toml` (`[worker]
server_host`) oder wird mit `COMPANION_SERVER_HOST` überschrieben.

## Sensor-Pakete (ab M1)

Der Kern braucht nur die Standardbibliothek. Bild- und Sprachverarbeitung
laufen in Debian-proot mit den Extras `perception` und `voice` (D7):

```sh
sh <termux-checkout>/scripts/proot/setup-sensors.sh   # in Debian; nutzt den Termux-Checkout mit
sh scripts/termux/setup-audio.sh           # Mikrofon in Termux
sh scripts/termux/build-whisper-cpp.sh     # whisper.cpp in Termux
sh <termux-checkout>/scripts/proot/setup-dashboard.sh # Dashboard (FastAPI) in Debian, nord2-01
```

Dashboard ohne Geräte ausprobieren (mit Extra `dashboard`):
`python -m companion.dashboard --demo`, dann http://127.0.0.1:8000/.

## Kamera und Mikrofon ausschalten (Datenschutz)

Auf nord2-01 in Termux (wirkt in ≤ 1 s, bleibt auch nach Neustart aus):

```sh
python -m companion privacy                 # Stand anzeigen
python -m companion privacy camera off      # bzw. microphone, all; on
```

Im Dashboard gibt es dafür Knöpfe, aber nur mit gesetztem
`[dashboard] token`. Die App IP Webcam hält die Kamera weiter offen; ganz aus
ist sie erst, wenn die App gestoppt wird (docs/API.md §3f, D15).

## Docker (Tower/Entwicklung)

```sh
docker compose up --build    # startet einen Server und einen Worker
```

## Konfiguration

TOML-Dateien in `config/`. Reihenfolge: `--config` → `COMPANION_CONFIG` →
`config/local.toml`. Umgebungsvariablen überschreiben Dateiwerte
(`COMPANION_NODE_ID`, `COMPANION_ROLE`, `COMPANION_SERVER_HOST`,
`COMPANION_SERVER_PORT`, `COMPANION_SERVER_BIND`, `COMPANION_LOG_LEVEL`,
`COMPANION_LOG_STDOUT`, `COMPANION_DASHBOARD_TOKEN`, `COMPANION_HOME`).

## Dokumentation

[ARCHITECTURE](docs/ARCHITECTURE.md) · [API](docs/API.md) ·
[DECISIONS](docs/DECISIONS.md) · [HARDWARE](docs/HARDWARE.md) ·
[SECURITY](docs/SECURITY.md) · [TESTING](docs/TESTING.md) ·
[ROADMAP](docs/ROADMAP.md) · [CHANGELOG](CHANGELOG.md) ·
[M0-Abschlussbericht](docs/reports/M0.md)
