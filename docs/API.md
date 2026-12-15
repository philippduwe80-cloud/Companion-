# Schnittstellen

## 1. Netzwerkprotokoll Core ↔ Worker (Schema-Version 1)

- Transport: TCP, Standardport 8765, eine Nachricht pro Zeile (UTF-8-JSON,
  Ende `\n`), max. 1 MiB pro Zeile.
- Jede Nachricht hat diese Hülle:

```json
{
  "type": "heartbeat",
  "schema_version": 1,
  "message_id": "6f1c…",
  "timestamp": "2026-12-07T12:00:00.000000+00:00",
  "source": "nord2-02",
  "payload": {}
}
```

| Feld | Pflicht | Bedeutung |
|---|---|---|
| `type` | ja | Nachrichtentyp (Tabelle unten) |
| `schema_version` | ja | muss `1` sein, sonst `error` |
| `message_id` | ja | eindeutige ID (UUID) |
| `timestamp` | ja | Sendezeit, ISO 8601 UTC |
| `source` | ja | Absender-Knoten; nach Registrierung muss er der `node_id` entsprechen |
| `payload` | ja | Objekt, Inhalt je Typ |

### Worker → Core

| type | payload | Antwort |
|---|---|---|
| `register` | `node_id`, `device_model`, `architecture`, `capabilities: [{name, installed, loaded}]` | `registered` oder `error` |
| `heartbeat` | `resources: {ram_available_mb, …}`, optional `clock: {offset_s, rtt_s, samples}` (ab M1b.1) | `heartbeat_ack` |
| `task_status` | `task_id`, `status: accepted\|running` | – (bei Fehler `error`) |
| `task_result` | `task_id`, `status: completed\|failed`, `result: {}` | – |
| `event` | `name`, `data: {}`, optional `confidence` (0–1) | – |

### Core → Worker

| type | payload |
|---|---|
| `registered` | `node_id`, `accepted: true`, `heartbeat_timeout` |
| `heartbeat_ack` | `ack`: `message_id` des Heartbeats, `received_at`: Empfangszeit beim Core (ab M1b.1) |
| `task_assign` | `task_id`, `task_type`, `parameters: {}` |
| `error` | `message` |

### Ablauf

1. Worker verbindet sich (Timeout `connect_timeout`), sendet sofort `register`.
2. Core antwortet `registered`. Existiert bereits eine Verbindung mit derselben
   `node_id`, wird sie geschlossen und ersetzt.
3. Worker sendet alle `heartbeat_interval` Sekunden `heartbeat`, Core antwortet
   jeweils `heartbeat_ack`.
4. Kommt beim Core `heartbeat_timeout` Sekunden nichts an, trennt er. Kommt
   beim Worker 3 × `heartbeat_interval` nichts an, baut er neu auf.
5. Aufgaben: `task_assign` → `task_status accepted` → `task_status running` →
   `task_result`. Bricht die Verbindung vorher ab, setzt der Core die Aufgabe
   auf `failed` (`worker_disconnected`).

Eingebaute Aufgabentypen: `test` (Echo der Parameter) und `privacy.set`
(M1.7, D15): `parameters: {"sensors": {"camera": bool, "microphone": bool}}`,
Ergebnis `{"applied": {…}}`; der Worker speichert den Stand in
`runtime/privacy.json`. Weitere Typen über
`WorkerAgent.register_handler(task_type, async_handler)`. Der Server vergibt
Aufgaben nach Fähigkeit (`TaskManager.submit_task`) oder an einen bestimmten
Worker (`TaskManager.assign`).

### Uhrzeitabgleich (M1b.1, D21)

Aus Sendezeit des Heartbeats (`t0`, Hülle), `received_at` (`t1`), Sendezeit
des `heartbeat_ack` (`t2`, Hülle) und dessen Empfang (`t3`) berechnet der
Worker wie NTP `offset_s = ((t0 − t1) + (t3 − t2)) / 2` (Worker-Uhr minus
Core-Uhr) und `rtt_s = (t3 − t0) − (t2 − t1)`. Von den letzten 8 Messungen
zählt die mit der kürzesten Laufzeit; sie geht als `clock` im nächsten
Heartbeat an den Core. Der Core prüft `|offset_s|` gegen
`[server] max_clock_offset` (Standard 0,1 s) und meldet `clock.offset` bei
jedem Zustandswechsel. Uhren werden nicht gestellt (`companion.core.clock`).

### Kompatibilität

Die Felder `clock` und `received_at` sind optional; ältere Worker und
Server ignorieren sie.

Inkompatible Änderungen erhöhen `schema_version`. Nachrichten mit anderer
Version werden mit `error` beantwortet.

## 2. Event-Bus (intern)

`Event`-Felder: `source`, `name`, `payload`, `confidence` (optional, 0–1),
`event_id`, `created_at` (UTC), `schema_version`.

| Ereignis | Quelle | payload |
|---|---|---|
| `system.startup` | core | `node_id` |
| `system.heartbeat` | heartbeat | `status` |
| `module.failed` | core | `module`, `error` |
| `worker.connected` | Server-Knoten | `node_id`, `device_model`, `reconnect` |
| `worker.disconnected` | Server-Knoten | `node_id`, `reason` |
| `task.<status>` | Worker-ID | `task_id` |
| `clock.offset` | Server-Knoten | `node_id`, `offset_s`, `rtt_s`, `ok`, `max_offset_s` (bei Wechsel ok ↔ zu groß) |
| `spatial.person` | Server-Knoten (`fusion`) | siehe §3g |
| `spatial.presence` | Server-Knoten (`fusion`) | siehe §3g |
| beliebig (Worker-`event`) | Worker-ID | `data` |

Abonnieren mit `bus.subscribe(name)` oder `bus.subscribe("*")`. Volle Queues
verwerfen das älteste Ereignis.

## 3. Sensordaten (Sensorschema-Version 1, ab M1)

Sensordaten reisen als Worker-`event`; `payload.name` wählt das Schema,
`payload.data` enthält die Felder, `payload.confidence` die Gesamtkonfidenz.
Der Server prüft bekannte Sensorereignisse (`companion.core.sensor_schema`)
und beantwortet ungültige mit `error`; andere Ereignisnamen gehen ungeprüft
durch. Bilder und Audio werden nie übertragen.

Pflichtfelder in jedem `data`:

| Feld | Bedeutung |
|---|---|
| `sensor` | Sensor-Kennung, z. B. `nord2-02/camera0` |
| `captured_at` | Aufnahmezeitpunkt, ISO 8601 mit Zeitzone (nicht Sendezeit) |
| `schema` | Sensorschema-Version, `1` (Standard) |

Unbekannte Felder werden abgewiesen.

| Ereignis | Felder | Hinweis |
|---|---|---|
| `sensor.state` | `sensor_type` (`camera`, `microphone`, `depth`), `enabled`, `recording` | `recording` nur bei `enabled` |
| `audio.level` | `rms_dbfs`, `peak_dbfs` (−120…0), `window_ms` | RMS ≤ Spitze |
| `audio.vad` | `active`, optional `duration_s` | `duration_s` nur beim Ende (`active=false`) |
| `speech.transcript` | `text`, `language`, `ended_at`, `model`, `processing_s` | `captured_at` = Beginn der Äußerung |
| `vision.person` | `count` (≥ 0), optional `camera` | bei jeder Änderung |
| `vision.pose` | `person_index`, `image_width`, `image_height`, `landmarks` (33 × `{x, y, z, visibility}`), optional `world_landmarks` (33 Punkte), `position` `[x, y, z]`, `position_status`, `camera` | siehe unten |
| `camera.info` | `camera`, `role` (`main`/`sub`), `kind` (`rgb`/`rgbd`), `fov_h_deg`, `fov_v_deg` (0 = unbekannt), `transform` (`{position, orientation, valid_from}` oder `null`) | nach jeder Anmeldung je Kamera (M1b.1) |

`camera` (ab M1b.1) ist die Kamerakennung aus `[[cameras]]`, z. B.
`kinect0`; `sensor` ist `<knoten>/<kamera>`. Fehlt `camera` (Worker im
Stand M1a), gilt der Teil von `sensor` nach dem Schrägstrich.

`vision.pose`:

- `landmarks`: normierte Bildkoordinaten (0…1, x rechts, y unten), `z` relative
  Tiefe ohne Einheit; Reihenfolge wie MediaPipe
  (`companion.perception.schema.POSE_LANDMARK_NAMES`).
- `world_landmarks`: Meter, Ursprung zwischen den Hüften – Haltung, nicht
  Position im Raum.
- `position`: Kamerakoordinaten in Metern (x rechts, y unten, z vorwärts).
  `position_status` ist `observed` (gemessen, nur mit Tiefe), `assumed`
  (geschätzt) oder `unknown` (dann ohne `position`). Ohne RGB-D höchstens
  `assumed` (CLAUDE.md 5.2).

Beispiel:

```json
{"type": "event", "source": "nord2-01", "payload": {
  "name": "speech.transcript", "confidence": 0.82,
  "data": {"sensor": "nord2-01/mic0", "captured_at": "2026-12-08T10:00:00+00:00",
           "schema": 1, "text": "Wo liegt der Akkuschrauber?", "language": "de",
           "ended_at": "2026-12-08T10:00:02.4+00:00", "model": "whisper.cpp/small",
           "processing_s": 1.9}}}
```

## 3a. Sensorquellen (M1.2, Python-Schnittstelle)

Kamera und Mikrofon werden über austauschbare Quellen gelesen; Dienste und
Tests nutzen dieselbe Schnittstelle. Rohdaten bleiben im Speicher.

**Audio** (`companion.voice.sources`, nur Standardbibliothek):

```python
with open_audio_source("parec") as source:  # AudioSource
    for chunk in source.chunks(chunk_ms=50):  # AudioChunk
        chunk.pcm, chunk.offset_s, chunk.captured_at, chunk.duration_s
```

| Kurzbeschreibung | Klasse | Zweck |
|---|---|---|
| `parec`, `parec:<gerät>` | `ParecSource` | PulseAudio-Mikrofon (Termux, D8) |
| `command:<befehl>` | `CommandAudioSource` | beliebiger Befehl mit s16le mono auf stdout, z. B. ffmpeg |
| `wav:<pfad>` | `WavFileSource` | WAV 16-bit mono, im Aufnahmetakt (Wiederholung) |
| `silence`, `tone` | `SyntheticAudioSource` | Mock: Stille bzw. Ton/Stille-Wechsel |
| – | `PcmSource` | Mock: PCM-Bytes aus dem Speicher |

Format immer s16le mono, Standard 16 kHz. `read()` liefert `None`, wenn die
Quelle endet; `close()` darf aus einem anderen Thread kommen (beendet ein
blockierendes `read`). Fehler beim Öffnen: `SourceError`.

**Bild** (`companion.perception.sources`, OpenCV/numpy erst beim Öffnen):

```python
with open_frame_source("http://127.0.0.1:8080/video", width=1088) as source:
    for frame in source.frames():  # Frame
        frame.rgb, frame.index, frame.captured_at, frame.size
```

| Kurzbeschreibung | Klasse | Zweck |
|---|---|---|
| `http://…`, `rtsp://…` | `CaptureFrameSource` | Stream (IP Webcam), neu verbinden mit 1–30 s Wartezeit |
| Videodatei, `0`, `1` … | `CaptureFrameSource` | Datei endet normal; Kamera-Nummer nur Linux/Tower |
| `*.jpg`, `*.png` | `ImageFrameSource` | Foto endlos wiederholt |
| `synthetic` | `SyntheticFrameSource` | Rauschen ohne Person (Grundlast) |
| – | `ReplayFrameSource` | Mock: vorgegebene Bilder |

`frame.rgb` ist ein RGB-Array H×W×3 (uint8). Die Auswahl der Quelle per
Konfiguration folgt mit den Diensten (M1.3/M1.4).

## 3b. Audio-Dienst (M1.3)

`VoiceModule` (`companion.voice.service`) läuft als Modul im Server-Knoten,
wenn `[voice] enabled = true` (Konfiguration siehe `config/nord2-01.toml`).
Er veröffentlicht auf dem Event-Bus (Quelle `<knoten>/microphone`):

| Ereignis | Wann | Inhalt |
|---|---|---|
| `sensor.state` | Start und Ende der Aufnahme | `sensor_type=microphone`, `recording` |
| `audio.level` | alle `level_interval` s | mittlerer RMS- und Spitzenpegel (dBFS) |
| `audio.vad` | Beginn/Ende einer Äußerung | `active`, beim Ende `duration_s` |
| `speech.transcript` | nach der Transkription | `text`, `model`, `processing_s`, Beginn/Ende |
| `voice.recovered` | Quelle verstummt (nur Nullen) und neu geladen | `silent_s`, `count` (Betriebsmeldung, kein Sensorschema) |

Ablauf: Aufnahme-Thread (Quelle → Pegel → Energie-VAD) und
Transkriptions-Thread (whisper-server, Rückstau gebündelt, `audio_ctx` je
Länge). Geräuschtexte („*Klingeln*“) werden verworfen. Rohaudio wird nach
der Transkription verworfen, nie gespeichert. Endet die Quelle oder stürzt
whisper-server ab, beendet sich das Modul mit Fehler und der Core startet es
mit Backoff neu. Der Observer protokolliert `audio.level` nur auf DEBUG;
Transkripte stehen im Log (INFO).

## 3c. Bild-Dienst (M1.4)

Läuft auf dem Worker mit Kamera (nord2-02), wenn dort `[vision] enabled = true`
(Vorlage `config/nord2-02.toml`). Der Worker in Termux startet
`python -m companion.perception` über den `launcher` (Standard
`proot-distro login debian --`) in Debian-proot, wo MediaPipe installiert ist
(D7), und leitet dessen Ausgabe an den Server weiter
(`companion.device.bridge.ProcessEventBridge`, D12).

Prozessschnittstelle: je Zeile auf stdout ein JSON-Objekt
`{"name": "<ereignis>", "data": {…}}` mit Sensordaten nach Schema v1;
Meldungen auf stderr (`LEVEL companion…: Text`). Mit `--watch-stdin` endet der
Prozess, sobald stdin geschlossen wird (Worker weg). Exit-Codes: 0 beendet
auf Anforderung, 3 Bildquelle fehlt oder endet, 4 MediaPipe/Modell fehlt.

| Ereignis | Wann | Inhalt |
|---|---|---|
| `sensor.state` | Start und Ende | `sensor_type=camera`, `recording` |
| `vision.person` | Änderung der Personenzahl, sonst alle `presence_interval` s | `count` |
| `vision.pose` | je Bild mit Person, höchstens `max_pose_rate`/s (0 = jedes Bild) | 33 Punkte (Bild und relativ 3D) |

Sensorname `<knoten>/camera`. Die Brücke verwirft Ereignisse ohne
Verbindung zum Server (kein Puffer), startet den Prozess bei Ende mit
2–60 s Backoff neu und beendet beim Stopp die ganze Prozessgruppe
(SIGTERM, nach 5 s SIGKILL). Bilder bleiben im Speicher (§8). Der Server
prüft jedes Ereignis gegen das Schema; der Observer protokolliert
`vision.person`/`vision.pose` nur auf DEBUG.

Allein starten (in Debian, zum Prüfen):

```
python -m companion.perception --model runtime/models/pose_landmarker_lite.task [--source URL] [--max-pose-rate N]
```

Ab M1b.1 startet der Worker einen Bild-Dienst je Kamera aus `[[cameras]]`
(D19, Name `vision-<kamera>`, Sensor `<knoten>/<kamera>`, Argument
`--camera`); ohne `[[cameras]]` genau einen wie oben. Quelle `mock-rgbd`
startet die Kette ohne Hardware und ohne MediaPipe (§3g); bei RGB-D-Quellen
ergänzt die Kette `position` aus der Tiefe (`position_status=observed`).

## 3d. Kalibrierung und Kameramodell (M1.5)

`companion.perception.camera_model.CameraIntrinsics` (nur Standardbibliothek):
Lochkamera mit Verzerrung `k1, k2, p1, p2, k3` wie OpenCV. Koordinaten:
x rechts, y unten, z Blickrichtung, Meter.

| Methode | Ergebnis |
|---|---|
| `pixel_to_ray(u, v)` | Einheitsvektor des Sehstrahls |
| `pixel_to_point(u, v, depth)` | Raumpunkt bei Tiefe `depth` (entlang z, wie RGB-D) |
| `project(point)` | Pixel eines Raumpunkts |
| `ray_angles(u, v)` | Winkel rechts/unten in Grad |
| `normalized_to_pixel(x, y)` | MediaPipe-Koordinaten 0…1 → Pixel |
| `scaled(w, h)` | gleiche Kamera für kleinere Bilder (z. B. 640 breit) |
| `save(path)`, `load(path)` | JSON, `format: 1`, Metadaten unter `meta` |

Kalibrierdatei: `runtime/calibration/<sensor>.json` (z. B.
`nord2-02-camera.json`), gilt für eine feste Auflösung und Fokuseinstellung.

```
python -m companion.perception.board [--cols 9 --rows 6 --square-mm 25]
python -m companion.perception.calibrate --sensor nord2-02/camera --square-mm 25 [--views 20]
python -m companion.perception.calibrate --sensor nord2-02/camera --square-mm 25 --verify
```

`calibrate` speichert keine Bilder, nur Eckpunkte im Speicher; Exit-Code 0
gespeichert, 1 zu wenige Ansichten oder Fehler, 2 Quelle/Datei fehlt.
`--verify` meldet einmal pro Sekunde den Abstand Kamera → Brettmitte.

## 3e. Dashboard (M1.6)

Browser-Seite mit Knotenstatus, Modulen, Sensoren (Aufnahmeanzeige), Pegel,
Sprachaktivität, letzten Transkripten, Personenzahl und Pose als
Strichfigur, dazu oben die Aufnahmeanzeige mit Schaltern für Kamera und
Mikrofon (M1.7, §3f; Schalter nur mit Token). Es gibt
kein Kamerabild und keinen Ton: auf dem Bus liegen nur strukturierte
Sensordaten (D8).

**Aufbau (D14):** `DashboardModule` (`companion.dashboard.feed`, nur
Standardbibliothek) läuft im Server-Knoten, wenn `[dashboard] enabled =
true`. Es startet `python -m companion.dashboard --stdin-feed` per
`[dashboard] launcher` in Debian-proot (wie der Bild-Dienst, D12), startet
es mit Backoff neu und schreibt JSON-Zeilen in dessen stdin:

| `type` | Wann | Inhalt |
|---|---|---|
| `hello` | einmal je Start, erste Zeile | `feed_version` (1), `node`, `token`, `controls` (Schalten erlaubt), `sent_at` |
| `snapshot` | alle `snapshot_interval` s (2 s) | `node`, `workers` (wie Konsole `workers`), `modules` (Status je Modul), `bus_dropped`, `privacy` (Schalter, §3f) |
| `event` | jedes Bus-Ereignis | `name`, `source`, `created_at`, `confidence`, `payload` (bei `vision.pose` ohne `world_landmarks`) |

Endet stdin (Server beendet), endet das Dashboard. Das Token reist über
stdin, nicht über die Kommandozeile. Rückweg (M1.7): Schaltwünsche schreibt
das Dashboard als `{"name": "privacy.request", "data": {"sensor": …,
"enabled": …}}` auf stdout; der Server nimmt sie nur an, wenn ein Token
gesetzt ist, und verwirft alle anderen Zeilen.

**HTTP** (FastAPI/uvicorn, `[dashboard] host`/`port`, Standard
`0.0.0.0:8000`):

| Pfad | Inhalt |
|---|---|
| `GET /` | Seite (`dashboard/static/`), ohne Build-Schritt und ohne Fremdskripte |
| `GET /api/state` | Zustand als JSON (Aufbau wie unten) |
| `GET /api/stream` | Zustand als Server-Sent Events (`data: {…}`), bei Änderung höchstens alle 0,2 s, sonst einmal je Sekunde |
| `GET /healthz` | `{"ok": true, "feed_connected": …}`, ohne Token |
| `POST /api/privacy` | Body `{"sensor": "camera"\|"microphone", "enabled": bool}` (JSON) → 202; ohne gesetztes Token 403, falsches Token 401, ungültig 400/415 |

Mit Token (`[dashboard] token` bzw. `COMPANION_DASHBOARD_TOKEN`) braucht
jede andere Anfrage `?token=…` oder das Cookie `companion_token`, das beim
ersten Aufruf mit richtigem Token gesetzt wird; sonst 401. Ohne Token ist
die Seite für alle im WLAN lesbar.

Zustand (`/api/state`): `feed` (`connected`, `node`, `age_s`, `lines`,
`invalid`), `server` (letzte Momentaufnahme + `age_s`), `controls`,
`privacy` (je Sensortyp `enabled`, `changed_at`, `by`), `sensors` (je
Sensor `sensor_type`, `enabled`, `recording`), `audio` (`level`, `vad`,
`transcripts`), `vision` (`persons`, `pose` mit `landmarks` als
`[x, y, visibility]`, `pose_rate` je Sekunde über 5 s), `notices`
(`worker.connected`/`disconnected`, `module.failed`, `voice.recovered`,
`privacy.changed`, `system.startup`). `age_s` misst das Dashboard selbst ab Empfang, damit
abweichende Uhren der Geräte nicht stören.

```
python -m companion.dashboard --stdin-feed [--host H --port P --transcripts N]
python -m companion.dashboard --demo [--host H --port P]   # Vorführdaten
```

Exit-Codes: 0 ok, 3 keine gültige `hello`-Zeile, 4 FastAPI fehlt bzw.
Port belegt oder ungültige Argumente.

## 3f. Datenschutz-Schalter (M1.7, D15)

Schalter je Sensortyp `camera` und `microphone`, geführt vom Modul
`privacy` im Server (`companion.modules.privacy`), Bausteine in
`companion.core.privacy` (nur Standardbibliothek).

- **Datei** `runtime/privacy.json` (Server und Worker):
  `{"schema_version": 1, "sensors": {"camera": {"enabled": false,
  "changed_at": "…", "by": "cli|dashboard|server"}, …}}`. Fehlt sie, ist
  alles an; ist sie unlesbar oder ungültig, ist alles **aus**.
- **Schalten:** `companion privacy …` (§4) schreibt die Datei, der Server
  übernimmt sie innerhalb von 1 s; das Dashboard über `POST /api/privacy`
  (§3e).
- **Wirkung:** Mikrofon (Server): `VoiceModule` schließt die Quelle und
  entlädt bei `parec` `module-sles-source` (`ParecSource.release`); beim
  Einschalten wird es neu geladen. Kamera (Worker): `SwitchedBridge` beendet
  den Bild-Dienst bzw. startet ihn wieder.
- **Ereignisse:** `privacy.changed` (Server, `payload.sensors` wie in der
  Datei, beim Start mit `reason: "start"`); `sensor.state` mit
  `enabled: false, recording: false` vom ausgeschalteten Sensor, die Kamera
  meldet das auch auf jedes `privacy.set` hin, solange sie aus ist.
- **Grenze:** IP Webcam hält die Kamera offen, auch wenn der Bild-Dienst
  beendet ist; ganz aus nur durch Stoppen der App.

## 3g. Kameras, Raumkoordinaten, Zusammenführung (M1b.1)

**Konfiguration** je Gerät (Vorlage `config/tower.toml`):

```toml
[[cameras]]
id = "kinect0"          # Kennung, ohne / und Leerzeichen
role = "main"           # main oder sub; höchstens eine main je Gerät
kind = "rgbd"           # rgb oder rgbd
fov_h_deg = 70.6        # Bildwinkel, 0 = unbekannt
fov_v_deg = 60.0
source = "mock-rgbd"    # Bildquelle; leer = [vision] source
position = [0.1, 2.0, 1.8]      # Meter, Raumkoordinaten; leer = nicht eingemessen
orientation = [0.0, 15.0, 0.0]  # Grad: gieren, nicken (+ = nach unten), rollen
pose_since = "2026-12-15T00:00:00+00:00"  # ab wann die Lage gilt; leer = immer
```

**Koordinaten** (`companion.spatial.transform`, D20): Raum rechtshändig in
Metern, x/y waagerecht, z nach oben. Kamera optisch wie OpenCV (x rechts,
y unten, z Blickrichtung). Gieren 0° = Blick entlang +x, 90° = +y; Nicken
positiv = nach unten; Rollen positiv = rechte Kameraseite tiefer. Jede Lage
hat `valid_from`; zu einer Aufnahme gilt die jüngste Lage mit
`valid_from ≤ captured_at` (`TransformStore.lookup`). Ein `TransformStore`
lässt sich als JSON speichern (`runtime/camera-poses.json`, Format 1).

**Zusammenführung** (Server-Modul `fusion`, `companion.spatial.fusion`):
nimmt `camera.info`, `vision.pose`, `vision.person` und gibt weiter:

| Ereignis | Felder |
|---|---|
| `spatial.person` | `sensor`, `camera` (`<knoten>/<kamera>`), `camera_role`, `cameras` (beteiligte Kameras), `captured_at` (Server-Zeit), `clock_offset_s` (abgezogener Versatz oder `null`), `fused` (`false`), `person_index`, `position` (Raum, Meter, oder `null`), `position_status`, `camera_position` (Kamerakoordinaten oder `null`) |
| `spatial.presence` | wie oben ohne Personenfelder, dazu `count` |

Strategie in M1b: `passthrough` – jede Beobachtung einzeln, auch bei
mehreren Kameras (D22). Ohne bekannte Lage bleibt `position` leer und
`position_status` `unknown`. Ungültige Eingaben werden verworfen und
gezählt (`snapshot()["dropped"]`). Die Lagen aus `camera.info` tragen die
Zeit des Workers; der Versatz (≤ `max_clock_offset`) wird dort nicht
korrigiert.

**RGB-D-Mock** (`companion.perception.rgbd`, Quelle `mock-rgbd`, braucht
numpy): rechnet Farb- und Tiefenbild (512 × 424, 70,6°, Tiefe `uint16` in
mm, 0 = ungültig, 0,5–4,5 m wie Kinect v2) mit gemeinsamem Zeitstempel für
einen Raum 5 × 4 × 2,6 m und eine Person (Zylinder 1,75 m), die zwischen
(2,0; 1,2) und (3,8; 2,8) hin- und hergeht. Die Kamera steht an ihrer
konfigurierten Lage (sonst (0,1; 2,0; 1,8), 15° nach unten).
`MockPoseDetector` liefert die 33 Punkte dieser Person; die Position kommt
aus der Tiefe an der Hüftmitte (`companion.perception.depth`, vorläufig bis
M1b.6) und liegt auf der Körpervorderseite.

## 4. Kommandozeile

```
companion [--config PFAD] status            Knoten- und Ordnerstatus
companion [--config PFAD] server [--console]
companion [--config PFAD] worker
companion [--config PFAD] run [--console]   Rolle aus [node] role
companion [--config PFAD] privacy [camera|microphone|all] [on|off]
                                            Datenschutz-Schalter (§3f);
                                            ohne on/off nur anzeigen
```

`privacy … on|off` geht nur auf dem Server-Knoten (sonst Exit-Code 2).

Exit-Codes: 0 ok, 1 Laufzeitfehler bzw. fehlende Ordner bei `status`,
2 Konfigurationsfehler.

Messungen (M1.1, docs/TESTING.md):

```
python -m companion.bench [--out runtime/bench] {info,thermal,mic,stt,listen,pose} …
```

`listen` ist die Live-Kette Mikrofon (parec) → Energie-VAD → Transkription
in einem Arbeits-Thread. Standard-Backend `whisper-server` (whisper.cpp)
läuft als lokaler Dienst auf 127.0.0.1 (Port 8178) und behält das Modell
geladen; Äußerungen gehen als WAV im Speicher per HTTP dorthin, ohne Datei.
Die Backends `whisper.cpp` (whisper-cli) und `faster-whisper` nutzen je
Äußerung eine temporäre Datei, die sofort gelöscht wird. Jedes Transkript
wird gegen `speech.transcript` geprüft (`schema_errors`). Texte stehen nur
mit `--protocol` im Ergebnis und in `listen-<zeit>/protocol.jsonl`.

## 5. Geplant

Verwaltung per FastAPI; ROS 2 erst mit M6 (D17), siehe docs/ROADMAP.md.
