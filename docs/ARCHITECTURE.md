# Architektur

Stand: M1b.1. Ziel-Architektur siehe CLAUDE.md §5; dieses Dokument beschreibt,
was umgesetzt ist, und wie neue Module andocken.

## Verzeichnisse

```
config/        TOML-Konfiguration je Knoten (local.toml ist gerätespezifisch, nicht im Git)
data/          persistente Daten (memory/, events/, objects/) – nicht im Git
logs/          Logdateien – nicht im Git
runtime/       PID-Dateien, Sockets – nicht im Git
scripts/       Start-/Stop-Skripte, Termux-Einrichtung
src/companion/ Python-Paket
tests/         pytest-Suite
docs/          Dokumentation
```

## Paket `companion`

| Modul | Verantwortung |
|---|---|
| `cli.py` | Kommandozeile, lädt Konfiguration, richtet Logging ein |
| `config.py` | TOML + Umgebungsvariablen → geprüfte, unveränderliche `CompanionConfig` |
| `nodes.py` | setzt Server- bzw. Worker-Knoten zusammen, Signalbehandlung |
| `core/events.py` | `Event` (Quelle, Name, Payload, Konfidenz, Zeit, Schema-Version) |
| `core/bus.py` | `EventBus`: Publish/Subscribe im Prozess, begrenzte Queues, nicht blockierend |
| `core/module.py` | `CompanionModule`: Basisklasse für einzeln start-/stoppbare Dienste |
| `core/runtime.py` | `CompanionCore`: startet Module, Supervisor mit Neustart-Backoff |
| `core/registry.py` | `WorkerRegistry`: bekannte Worker, Verbindungs- und Ressourcenzustand |
| `core/tasks.py` | `TaskManager`: Aufgabenvergabe nach Fähigkeit, Zustandsverfolgung |
| `core/logging_setup.py` | Konsolen- und rotierendes Datei-Logging |
| `device/protocol.py` | Nachrichtenformat, Kodierung, Prüfung |
| `device/transport.py` | `LineConnection`: JSON-Zeilen über TCP, Timeouts, Keepalive |
| `device/server.py` | `WorkerServer`: nimmt Worker an, Heartbeat-Timeout, Weiterleitung auf den Bus |
| `device/worker.py` | `WorkerAgent`: Verbindung zum Core mit Reconnect, führt Aufgaben aus |
| `core/sensor_schema.py` | Sensorschema: Basisklasse, Prüfhilfen, Registry, `sensor.state` |
| `perception/schema.py` | Bilddaten: `vision.person`, `vision.pose` (33 Punkte) |
| `voice/schema.py` | Audio/Sprache: `audio.level`, `audio.vad`, `speech.transcript` |
| `voice/service.py` | Audio-Dienst: Pegel, VAD, Transkript auf den Bus, Selbstheilung (M1.3) |
| `voice/vad.py`, `voice/whisper.py`, `voice/levels.py` | Energie-VAD, whisper-server-Anbindung, Pegel |
| `voice/sources.py` | Audioquellen: PulseAudio, Befehl, WAV, Mocks (M1.2) |
| `perception/pose.py`, `perception/pipeline.py` | MediaPipe-Pose, Bild-Kette Quelle → Pose → Sensordaten (M1.4) |
| `perception/runner.py` | Bild-Dienst als Prozess, JSON-Zeilen auf stdout (`python -m companion.perception`) |
| `perception/camera_model.py` | Kameramodell: Pixel → Sehstrahl, Tiefe → Raumpunkt (M1.5, Standardbibliothek) |
| `perception/board.py`, `perception/calibrate.py` | Schachbrett-Vorlage, Kalibrierung mit OpenCV (M1.5) |
| `device/bridge.py` | `ProcessEventBridge`: startet Sensor-Prozess, leitet Zeilen per `send_event` weiter |
| `perception/sources.py` | Bildquellen: Stream mit Neuverbindung, Datei, Foto, Mocks (M1.2) |
| `dashboard/feed.py` | `DashboardModule` im Server: startet das Dashboard in Debian-proot und schreibt Zustand und Ereignisse in dessen stdin (M1.6, D14) |
| `dashboard/state.py` | Zustand des Dashboards aus den Feed-Zeilen (Standardbibliothek) |
| `dashboard/app.py`, `dashboard/runner.py`, `dashboard/static/` | FastAPI-Anwendung, Prozess `python -m companion.dashboard`, Browserseite (Extra `dashboard`) |
| `core/clock.py` | Uhrzeitabgleich: Versatz aus Heartbeats messen, prüfen (M1b.1, D21) |
| `spatial/transform.py` | Kameralage als zeitgestempelte Transformation, Kamera ↔ Raum (M1b.1, D20) |
| `spatial/cameras.py` | `[[cameras]]` → Lage und `camera.info` |
| `spatial/fusion.py` | `FusionModule` im Server: Erkennung → Raumkoordinaten, Server-Zeit; Durchreichen bei einer Kamera (M1b.1, D22) |
| `perception/rgbd.py` | RGB-D-Bilder (`RgbdFrame`), RGB-D-Mock mit Szene und Mock-Pose (M1b.1) |
| `perception/depth.py` | Tiefe an der Hüftmitte → Position in Kamerakoordinaten (vorläufig bis M1b.6) |
| `bench/` | Messskripte M1.1 (`python -m companion.bench`), schwere Pakete erst bei Bedarf |
| `modules/` | Beispielmodule `heartbeat`, `observer` |

Abhängigkeitsrichtung: `cli → nodes → device, core, modules`; `device → core`;
`core.tasks → device.protocol` (nur Nachrichtenformat);
`device.server → core.sensor_schema → perception.schema, voice.schema`;
`spatial → core, perception.schema` (Standardbibliothek);
`perception.rgbd → spatial.transform` (numpy erst beim Öffnen).
Der Kern nutzt keine Fremdpakete; nur `bench` (und ab M1.2 die
Sensormodule) importieren MediaPipe/OpenCV/faster-whisper, und zwar erst bei
Bedarf (D7).

## Laufzeit

**Server-Knoten** (`companion server`):
`CompanionCore` mit Modulen + `WorkerServer` in einer asyncio-Schleife.
Worker-Ereignisse und Verbindungsänderungen landen als `Event` auf dem Bus;
Module abonnieren sie dort. Mit `[voice] enabled = true` läuft dort auch der
Audio-Dienst `VoiceModule` (M1.3, API.md §3b): Aufnahme und Transkription in
eigenen Threads, whisper-server als Kindprozess, Ergebnisse als Sensordaten
auf dem Bus. Mit `[dashboard] enabled = true` startet das Modul
`dashboard` das Browser-Dashboard als Teilprozess in Debian-proot und
speist es über stdin (M1.6, API.md §3e, D14).

**Worker-Knoten** (`companion worker`): `WorkerAgent` hält dauerhaft eine
Verbindung zum Server, sendet Heartbeats mit Ressourcen, führt zugewiesene
Aufgaben über registrierte Handler aus und kann Ereignisse senden
(`send_event`). Mit `[vision] enabled = true` startet er zusätzlich den
Bild-Dienst als Teilprozess in Debian-proot (M1.4, API.md §3c, D12) und
leitet dessen Sensordaten an den Server weiter.

### Fehlertoleranz

| Fehlerfall | Verhalten |
|---|---|
| Modul wirft Ausnahme | Core startet neu nach 1, 2, 4, 8, 16 s; nach 5 Fehlversuchen `FAILED` + Ereignis `module.failed` |
| Server nicht erreichbar | Worker versucht es mit Backoff 1–30 s (±20 % Zufall) unbegrenzt weiter |
| WLAN weg, Verbindung halb offen | Worker: 3 Heartbeat-Intervalle ohne Antwort → Neuaufbau. Server: `heartbeat_timeout` ohne Nachricht → Trennung |
| Worker meldet sich neu an, alte Verbindung noch offen | Neue Verbindung ersetzt die alte, offene Aufgaben der alten werden `failed` |
| Ungültige Nachricht | `error`-Antwort, Verbindung bleibt bestehen |
| Programmfehler im Server-Handler | geloggt, `error`-Antwort, Verbindung bleibt bestehen |
| Prozessabsturz | `scripts/run-forever.sh` startet nach Pause neu |

## Neues Modul anlegen

```python
from companion.core.module import CompanionModule


class MyModule(CompanionModule):
    def __init__(self, bus):
        super().__init__("my-module", bus)
        self.queue = bus.subscribe("worker.connected")

    async def run(self):
        while not self.stop_event.is_set():
            ...
```

Registrierung in `nodes.py` (`core.register(...)`). Jedes Modul bekommt
eigene Tests in `tests/`.

## Noch nicht umgesetzt (bewusst)

ROS 2 (erst M6, D17), Fusion mehrerer Kameras (D22), Verwaltung per FastAPI (nur Anzeige bisher), Datenbanken, Prometheus/Grafana – siehe
docs/DECISIONS.md und docs/ROADMAP.md.
