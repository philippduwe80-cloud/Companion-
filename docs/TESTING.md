# Tests

## Ausführen

```sh
pip install -e ".[dev]"
pytest              # alle Tests (~4 s), ohne Hardware
ruff check .        # Lint
ruff format --check .
```

**Unter Termux (Android)** lässt sich ruff nicht über pip bauen (kein
Rust-Ziel für `aarch64-linux-android`). Stattdessen das Termux-Paket nehmen
und nur das Projekt per pip installieren:

```sh
pkg install ruff
pip install pytest
pip install -e .
pytest
ruff check . && ruff format --check .
```

Ohne Installation: `PYTHONPATH=src python -m pytest`.

Die FastAPI-Tests des Dashboards laufen nur mit `pip install -e ".[dev,dashboard]"`
(CI, Debian), sonst werden sie übersprungen.

## Aufbau

| Datei | Prüft |
|---|---|
| `test_config.py` | mitgelieferte Konfigurationen, Standardwerte, Umgebungs-Overrides, Fehlermeldungen |
| `test_logging.py` | Logging ohne stdout, Rotation der Logdatei, Übergabe der `[logging]`-Werte durch die CLI, Meldungen von `run-forever.sh` (Absturz, Neustart, Konfigurationsfehler) |
| `test_bus.py` | Event-Validierung, Verteilung inkl. Wildcard, kein Blockieren bei vollen Queues |
| `test_privacy.py` | Datenschutz-Schalter: Datei (kaputt = aus), Server-Modul, `privacy.set` an Worker, Kamera-/Mikrofon-Schaltung, CLI |
| `test_supervisor.py` | Neustart mit Backoff, Abschalten nach 5 Fehlern, Abbruch hängender Module |
| `test_protocol.py` | Kodierung, Pflichtfelder, Versionsprüfung, altes Format wird abgewiesen |
| `test_registry_tasks.py` | Registrierung, Ersetzen alter Verbindungen, Aufgaben-Zustände |
| `test_sensor_schema.py` | Sensorschema: alle Ereignisse hin und zurück über JSON, Pflichtfelder, Zeitstempel, Wertebereiche, Pose mit 33 Punkten, Positionsstatus |
| `test_bench.py` | Messskripte ohne Hardware: Statistik, Temperaturzonen, Pegel, Mikrofonstrom (Takt, Lücken, WAV), Wortfehlerrate, Echtzeitfaktor, Pose-Messschleife mit Fake-Erkenner |
| `test_clock.py` | Uhrzeitabgleich: Versatz/Laufzeit aus vier Zeitpunkten, beste Probe, Prüfung mit Zustandswechsel, Messung über echte Heartbeats |
| `test_spatial.py` | Kameralage (Gieren/Nicken/Rollen, Kamera ↔ Raum), Lage nach Zeitpunkt, `[[cameras]]`, `camera.info`, Kamerakennung in Nachrichten, Zusammenführung (Raumkoordinaten, Server-Zeit, ohne Lage, ungültige Eingaben), `camera.info` nach Anmeldung |
| `test_rgbd_mock.py` | RGB-D-Mock: synchrone Bilder, Bodengeometrie, Mock-Person landet an ihrer wahren Raumposition, Bild-Kette mit Tiefe, Bild-Dienst mit `mock-rgbd`, Befehl je Kamera (braucht numpy, im Extra `dev`) |
| `test_network.py` | Server und Worker über localhost: Aufgaben, Ereignisse, Reconnect nach Server-Neustart, Server noch nicht da, halb offene Verbindung (beidseitig), Fehlertoleranz, Prüfung von Sensordaten |

Hardware wird nicht benötigt; Netzwerk nur über `127.0.0.1` mit freien Ports.
Zeitkonstanten sind in den Tests auf Zehntelsekunden verkürzt.

## CI

GitHub Actions (`.github/workflows/ci.yml`): Lint und Tests mit Python 3.11,
3.12, 3.13, 3.14 (Termux-Stand) sowie ein Docker-Compose-Lauf, in dem sich ein Worker beim Server
registrieren muss.

## Manuelle Prüfung auf den Geräten (Abnahme M0)

1. Auf beiden Nord2 `sh scripts/termux/setup.sh <nord2-01|nord2-02>`;
   `companion status` zeigt alle Ordner `OK`.
2. nord2-01: `scripts/start.sh --console`; nord2-02: `scripts/run-forever.sh`.
   In der Konsole `workers` → nord2-02 `online`.
3. `task worker_agent test` → `tasks` zeigt `completed`.
4. WLAN an nord2-02 für ~30 s aus- und wieder einschalten → nord2-02
   verbindet sich ohne Eingriff neu (`workers`: `connect_count` steigt).
5. Server beenden (`quit`) und neu starten → Worker verbindet sich neu.
6. Beide Geräte neu starten → Companion startet über Termux:Boot.
   `logs/boot.log` enthält nur Zeilen von `run-forever[...]`
   (gestartet/neu gestartet/beendet), die App-Meldungen stehen in
   `logs/companion-<id>.log`. Nach `setup.sh` muss
   `~/.termux/boot/companion` die Zeile `COMPANION_LOG_STDOUT=false` enthalten.
7. Rotation: `max_bytes = 2000` in `config/local.toml` setzen, Companion
   einige Minuten laufen lassen → `companion-<id>.log.1` … entstehen, nie mehr
   als `backup_count` alte Dateien.

## Audio-Dienst (M1.3) auf nord2-01

Voraussetzung: whisper.cpp mit small-q8_0 (`scripts/termux/build-whisper-cpp.sh`),
Termux:API mit Mikrofon-Berechtigung, `sh scripts/termux/setup-audio.sh`.

1. In `config/local.toml` ergänzen (Vorlage in `config/nord2-01.toml`):
   `[voice]` mit `enabled = true`.
2. Läuft der Server über Termux:Boot, zuerst `sh scripts/stop.sh`. Dann im
   Vordergrund starten (Termux offen lassen):
   `PYTHONPATH=src python -m companion server`. Danach Neustart des
   Handys oder `sh scripts/run-forever.sh &` für den Dauerbetrieb.
3. Erwartung im Log: `sensor.state … recording: True`, beim Sprechen
   `audio.vad … active: True/False` und `speech.transcript` mit dem Text,
   in ca. 1–2 s nach Satzende.
4. Selbstheilung: Während der Server läuft, kurz in eine andere App wechseln
   und zurück. Erwartung nach ca. 5 s: Warnung „liefert seit 5 s nur Nullen“,
   `voice.recovered`, danach wieder Transkripte.
5. Strg+C: `recording: False`, whisper-server beendet (`pgrep whisper-server`
   leer).

## Bild-Dienst (M1.4) auf nord2-02

Voraussetzung: Debian-proot mit `scripts/proot/setup-sensors.sh` (wie M1.1),
IP Webcam läuft auf nord2-02, Server auf nord2-01 läuft.

1. Nach `git pull` (in Termux) kurz in Debian prüfen:

   ```
   cd ~/Companion && . ~/.venvs/companion/bin/activate
   python -m companion.perception --model runtime/models/pose_landmarker_lite.task
   ```

   Erwartung: JSON-Zeilen `sensor.state`, `vision.person`, bei Person im Bild
   `vision.pose`; Strg+C beendet mit `recording: false`.
2. In Termux in `config/local.toml` ergänzen (Vorlage `config/nord2-02.toml`):
   `[vision]` mit `enabled = true`.
3. Worker, falls über Termux:Boot gestartet, mit `sh scripts/stop.sh`
   anhalten, dann im Vordergrund starten:
   `PYTHONPATH=src python -m companion worker`.
   Erwartung: `vision: starte proot-distro …`, `Bildquelle geöffnet`, nach
   60 s `Pose: … fps` (ca. 7–8 fps wie in M1.1).
4. Auf nord2-01 im Server-Log: `nord2-02 -> sensor.state … camera`. Personen
   und Posen stehen nur auf DEBUG; zum Ansehen den Server mit
   `COMPANION_LOG_LEVEL=DEBUG` starten: `vision.person count 1`, sobald
   jemand im Bild ist, `count 0`, wenn niemand da ist.
5. Ausfälle: IP Webcam beenden und nach ca. 30 s wieder starten → der
   Bild-Dienst verbindet sich neu. Server auf nord2-01 anhalten → Worker meldet
   „keine Verbindung zum Core, … verworfen“, nach Serverstart geht es weiter.
6. Strg+C am Worker: `vision: beendet …`; danach in Termux und in Debian
   `pgrep -af companion.perception` leer.

## Kalibrierung (M1.5) auf nord2-02

1. Vorlage erzeugen (Termux oder Debian):
   `python -m companion.perception.board` → `runtime/calibration/schachbrett-9x6-25mm.svg`.
   Mit 100 % (tatsächliche Größe) drucken, flach auf Pappe kleben, ein Feld
   nachmessen.
2. In IP Webcam die Auflösung festlegen (dieselbe wie im Betrieb) und,
   wenn möglich, den Fokus festsetzen.
3. In Debian (venv aktiv), IP Webcam läuft, gemessene Feldgröße angeben:

   ```
   python -m companion.perception.calibrate --sensor nord2-02/camera --square-mm 25
   ```

   Brett langsam durchs Bild bewegen: Mitte, Ecken, nah, fern, schräg. Die
   Ausgabe sagt, welche Bildbereiche fehlen. Erwartung nach 20 Ansichten:
   `Gespeichert: runtime/calibration/nord2-02-camera.json`, Fehler unter
   1 px, Bildwinkel plausibel (Handy-Hauptkamera etwa 65–80° horizontal).
4. Prüfen: gleicher Befehl mit `--verify`. Brett in 1 m und 2 m Abstand
   halten (Maßband, gemessen bis zur Brettmitte): Anzeige höchstens etwa
   3 % daneben.

## Dashboard (M1.6) auf nord2-01

Voraussetzung: Debian-proot auf nord2-01, Server läuft in Termux.

1. Nach `git pull` (Termux) einmalig in Debian einrichten, **als root**,
   weil der Server Debian standardmäßig als root startet
   (`[dashboard] launcher`): in Termux `proot-distro login debian`, dann
   `sh /data/data/com.termux/files/home/Companion/scripts/proot/setup-dashboard.sh`.
   Erwartung am Ende: `FastAPI … | uvicorn …`. (Wer lieber den Benutzer
   `cluster` nutzt: Skript als `cluster` ausführen und
   `launcher = "proot-distro login debian --user cluster --"` setzen.)
2. Probe ohne Server, in Debian: `~/.venvs/companion/bin/python -m
   companion.dashboard --demo --host 0.0.0.0`. Im Browser (PC oder Handy im
   WLAN) `http://<ip-von-nord2-01>:8000/` öffnen. Erwartung: winkende
   Strichfigur, Pegel, alle 10 s ein Transkript, Abzeichen „● Aufnahme“.
   Strg+C beendet.
3. In Termux in `config/local.toml` ergänzen (Vorlage `config/nord2-01.toml`):
   `[dashboard]` mit `enabled = true`, optional `token = "…"`.
4. Server, falls über Termux:Boot gestartet, mit `sh scripts/stop.sh`
   anhalten, dann im Vordergrund: `PYTHONPATH=src python -m companion server`.
   Erwartung im Log: `Dashboard aktiv: http://0.0.0.0:8000/`, kurz danach
   `dashboard| companion.dashboard: Dashboard auf … (Feed vom Server, …)`.
5. Browser: `http://<ip-von-nord2-01>:8000/` (mit Token
   `…/?token=<token>`; ohne bzw. falsches Token: 401). Erwartung:
   „verbunden“, Knoten nord2-01 und nord2-02 online, Module mit Status.
   Sprechen → Pegel steigt, „Sprache“, danach das Transkript in der Liste.
   Person vor nord2-02 → Personenzahl 1, Strichfigur folgt der Bewegung,
   ca. 7–8 Posen/s; niemand im Bild → Figur verschwindet.
6. Ausfälle: Worker auf nord2-02 anhalten → nord2-02 nach ca. 15 s
   „disconnected“, Meldung `worker.disconnected`; Server mit Strg+C beenden
   → Seite zeigt „Dashboard nicht erreichbar“; in Termux und Debian ist
   `pgrep -af companion.dashboard` leer. Nach Serverstart verbindet sich die
   Seite von selbst wieder.

## Datenschutz-Schalter (M1.7) auf nord2-01 und nord2-02

Voraussetzung: M1.6 läuft (Server mit Dashboard auf nord2-01, Worker mit
Bild-Dienst auf nord2-02, Mikrofon an). Auf beiden Handys `git pull`, vor
Vordergrundstarts die Boot-Instanz mit `sh scripts/stop.sh` anhalten.

1. In `config/local.toml` auf nord2-01 `[dashboard] token = "…"` setzen
   (sonst gibt es keine Knöpfe). Server und Worker starten. Dashboard
   `http://<ip-von-nord2-01>:8000/?token=<token>`. Erwartung: Karte
   „Aufnahme“ oben, Kamera und Mikrofon „● Aufnahme“ mit Knopf
   „Ausschalten“. Ohne Token in der Konfiguration: keine Knöpfe, Hinweis
   „Nur Anzeige“.
2. Mikrofon im Dashboard ausschalten. Erwartung in ≤ 2 s: „Aus“, Pegel
   bleibt stehen, keine Transkripte mehr; Log `Mikrofon per
   Datenschutz-Schalter ausgeschaltet`; in Termux zeigt `pactl list short
   modules | grep sles` nichts; die grüne Mikrofonanzeige von Android
   erlischt (bitte beobachten, ob sie das tut). Einschalten → wieder
   „● Aufnahme“, Pegel und Transkripte laufen.
3. Kamera im Dashboard ausschalten. Erwartung: „Aus“, Strichfigur
   verschwindet; auf nord2-02 im Log `camera per Datenschutz-Schalter
   ausgeschaltet`, `pgrep -af companion.perception` leer. IP Webcam läuft
   weiter (bekannte Grenze). Einschalten → Pose kommt nach einigen Sekunden
   wieder.
4. Befehl: auf nord2-01 `python -m companion privacy all off`. Erwartung:
   Ausgabe `camera AUS …`, `microphone AUS …`; Dashboard zeigt innerhalb
   von ca. 1 s beide „Aus“. `python -m companion privacy` zeigt den Stand.
5. Neustart: Server und Worker beenden und neu starten (beide noch aus).
   Erwartung: beide bleiben „Aus“, kein Pose-Prozess, kein `parec`.
6. Ohne Server: Kamera ist aus, Server beenden, Worker auf nord2-02 neu
   starten. Erwartung: Bild-Dienst startet nicht (Worker merkt sich den
   Stand). Server wieder starten, `python -m companion privacy all on` →
   beides läuft wieder.
7. Auf nord2-02 `python -m companion privacy camera off` → Fehlermeldung
   „Schalten nur auf dem Server-Knoten“, nichts ändert sich.

## Gerüst M1b.1 mit RGB-D-Mock (ohne Hardware)

Läuft auf jedem Linux-Rechner mit Python ≥ 3.11 und numpy, z. B. im
Entwicklungsrechner oder später auf dem Tower. Zwei Terminals im Checkout:

1. Server: `companion --config config/nord2-01.toml server` mit
   `COMPANION_SERVER_BIND=127.0.0.1` (oder eigene Kopie mit
   `[logging] level = "DEBUG"`, um `spatial.person` im Log zu sehen).
2. Worker: Kopie von `config/tower.toml` mit `[worker] server_host =
   "127.0.0.1"` und `[vision] python` = Python mit numpy, dann
   `companion --config <kopie> worker`.
3. Erwartet im Server-Log: `Kameralage <knoten>/kinect0 ab …` (aus
   `camera.info`), danach `spatial.person` mit `position` in Raumkoordinaten
   (x zwischen etwa 1,8 und 3,6 m, y zwischen 1,0 und 2,6 m, z ≈ 0,93 m) und
   `position_status: observed`; nach dem ersten Heartbeat-Paar ein
   `clock_offset_s` nahe 0.
4. Worker beenden: im Server-Log `worker.disconnected`, kein Fehler.

Im Entwicklungscontainer am 2026-12-15 so durchlaufen (103 Bilder in 7 s,
alle mit Position).

## Abnahme M1a (M1.8) auf nord2-01 und nord2-02

Gesamtdurchlauf mit allen Diensten zugleich, so wie sie im Betrieb laufen
(Termux:Boot). Die Einzelprüfungen M1.3–M1.7 oben sind bereits bestanden
und werden nicht wiederholt. Ergebnisse trägt der Bericht
`docs/reports/M1a.md` ein.

Voraussetzung: Auf beiden Handys `git pull` und `sh scripts/termux/setup.sh
<nord2-01|nord2-02>`. `config/local.toml`: auf nord2-01 `[voice]` und
`[dashboard]` mit `enabled = true` und gesetztem `token`, auf nord2-02
`[vision]` mit `enabled = true`. IP Webcam auf nord2-02 läuft mit 1088×1088, `[vision] width = 1088` in
`config/local.toml` auf nord2-02 (Vorlage `config/nord2-02.toml`),
Kalibrierdatei `runtime/calibration/nord2-02-camera.json` mit
`"width": 1088, "height": 1088` vorhanden.

1. **Automatische Tests auf dem Gerät.** Boot-Instanz mit `sh scripts/stop.sh`
   anhalten. In Termux auf beiden Handys (fehlt pytest: `pip install pytest`,
   fehlt ruff: `pkg install ruff`):
   `pytest -q` und `ruff check . && ruff format --check .`.
   Zusätzlich in Debian, mit dem Python des venv (als derselbe Benutzer, der
   es eingerichtet hat; auf nord2-01 für das Dashboard root, also
   `proot-distro login debian`), `cd ~/Companion`, einmalig
   `~/.venvs/companion/bin/pip install pytest httpx`, dann
   auf nord2-02 `~/.venvs/companion/bin/python -m pytest -q tests/test_bench.py tests/test_calibration.py tests/test_sources.py`
   (OpenCV/numpy), auf nord2-01 `~/.venvs/companion/bin/python -m pytest -q tests/test_dashboard.py`
   (FastAPI). Erwartung: in Termux alles bestanden, 11 übersprungen (OpenCV,
   numpy, FastAPI fehlen dort absichtlich); in Debian ist jeweils nichts
   davon übersprungen. Zahlen notieren.
2. **Autostart.** Beide Handys neu starten, nichts von Hand starten.
   Erwartung nach ca. 1–2 min: Dashboard
   `http://<ip-von-nord2-01>:8000/?token=<token>` zeigt „verbunden“,
   nord2-01 und nord2-02 online, Kamera und Mikrofon „● Aufnahme“.
   `logs/boot.log` auf beiden enthält nur `run-forever[...]`-Zeilen.
3. **Alles zusammen.** Vor nord2-02 bewegen und dabei sprechen. Erwartung:
   Strichfigur folgt, Personenzahl 1; Pegel und „Sprache“ reagieren, das
   Transkript steht ca. 1–2 s nach Satzende in der Liste. Niemand im Bild →
   Figur verschwindet, Personenzahl 0.
4. **Ausfall Kamera-App** (offen aus M1.4 Schritt 5). IP Webcam beenden,
   ca. 30 s warten, wieder starten. Erwartung: im Log von nord2-02
   `Bildquelle unterbrochen, neuer Versuch …` (Wartezeit wächst bis 30 s),
   nach dem Start von IP Webcam `Bildquelle wieder verbunden`, danach ohne
   Eingriff wieder Posen im Dashboard (spätestens ca. 30 s später).
5. **Ausfall Server** (offen aus M1.4 Schritt 5). Auf nord2-01
   `sh scripts/stop.sh`. Erwartung: Dashboard „Dashboard nicht erreichbar“;
   auf nord2-02 im Log `keine Verbindung zum Core, … Ereignisse verworfen`;
   in Termux und Debian auf nord2-01 `pgrep -af "companion.dashboard|parec|whisper-server"`
   leer. Dann `sh scripts/run-forever.sh > logs/boot.log 2>&1 &` (oder Neustart des
   Handys) → Worker verbindet sich von selbst, Seite lädt sich neu, Posen
   und Transkripte laufen wieder.
6. **Worker beenden** (offen aus M1.4 Schritt 6). Auf nord2-02
   `sh scripts/stop.sh`. Erwartung: in Termux und Debian
   `pgrep -af companion.perception` leer; Dashboard zeigt nord2-02 nach
   ca. 15 s „disconnected“. Danach wieder starten wie in Schritt 5.
7. **WLAN-Ausfall.** WLAN an nord2-02 für ca. 30 s aus- und wieder
   einschalten. Erwartung: nord2-02 kurz „disconnected“, danach ohne
   Eingriff wieder online mit Posen.
8. **Schalter-Kurzprobe.** Auf nord2-01 `python -m companion privacy all off`
   → Dashboard zeigt beide „Aus“, keine Posen, keine Transkripte;
   `python -m companion privacy all on` → beides läuft wieder.
9. **Dauerlauf 1 h.** Alles laufen lassen, zwischendurch ins Bild gehen und
   sprechen. Am Anfang und am Ende auf beiden Handys festhalten:
   `ps -A -o pid,rss,etime,args | grep -E "companion|whisper|parec" | grep -v grep`.
   Danach prüfen:
   - `grep "Pose:" logs/companion-nord2-02.log | tail -5` → Bildrate notieren.
     M1.1 hatte 7–8 fps bei 640×480; 1088×1088 hat fast viermal so viele
     Pixel. Liegt sie deutlich unter 7 fps, kann `[vision] width = 640`
     helfen (Bild wird verkleinert, Kalibrierung lässt sich mit `scaled()`
     umrechnen);
   - `grep -E "ERROR|deaktiviert|neu gestartet" logs/companion-*.log logs/boot.log`
     → nichts Unerwartetes;
   - Speicher (RSS) am Ende nicht deutlich höher als am Anfang;
   - Transkripte kommen am Ende so schnell wie am Anfang.
10. **Keine Rohdaten gespeichert** (CLAUDE.md §8). Auf beiden Handys
    `find ~/Companion -newer config/local.toml -type f \( -name "*.wav" -o -name "*.pcm" -o -name "*.jpg" -o -name "*.png" -o -name "*.mp4" \)`
    → leer. `du -sh ~/Companion/logs ~/Companion/runtime` notieren.

## Messungen M1.1 auf den Nord2

Ziel: entscheiden, ob die Nord2 Pose-Erkennung und deutsche Transkription
schaffen und mit welchem Modell (D9). Jede Messung schreibt ein JSON nach
`runtime/bench/`; bitte die Dateien zurückmelden (oder den Inhalt in den
Thread kopieren). Die Messungen ändern nichts am System außer den genannten
Installationen. Handy dabei am Ladegerät, Display aus, Zimmertemperatur.

### Vorbereitung

Es gibt nur einen Checkout, den in Termux (z. B. `~/Companion`). Debian-proot
sieht das Termux-Home unter `/data/data/com.termux/files/home`, solange
Debian nicht mit `--isolated` gestartet wird; Debian bekommt nur eine eigene
virtuelle Umgebung für MediaPipe und faster-whisper. Audio misst nord2-01,
die Videoauswertung misst nord2-02 selbst: Die App „IP Webcam“ liefert das
Kamerabild lokal über `127.0.0.1`, MediaPipe wertet es in Debian auf
demselben Handy aus (D8). Gemessen wird die Auswertung (`detect_ms`, `fps`);
`capture_ms` zeigt nur, wie lange auf das nächste Bild gewartet wurde.

1. **Termux (nord2-01):** `git pull`, dann `sh scripts/termux/setup-audio.sh`
   (PulseAudio mit Mikrofon) und `sh scripts/termux/build-whisper-cpp.sh`
   (whisper.cpp + Modell small-q8_0, ca. 260 MB, Bauzeit einige Minuten).
2. **Debian (nord2-01), einmalig:**
   `sh /data/data/com.termux/files/home/Companion/scripts/proot/setup-sensors.sh`
   (Pfad an den eigenen Checkout anpassen). Als Benutzer ohne sudo
   installiert es die Systempakete nicht selbst, sondern nennt den
   apt-Befehl, der einmal als root aus Termux läuft
   (`proot-distro login debian -- sh -c 'apt-get …'`). Das Skript legt
   `~/Companion` in Debian als Verweis auf den Termux-Checkout an. Danach in
   jeder Debian-Sitzung (nicht in Termux!):
   `proot-distro login debian --user cluster`, dann
   `cd ~/Companion && . ~/.venvs/companion/bin/activate`.
   Ist der Pfad in Debian nicht sichtbar, Debian mit
   `proot-distro login debian --bind ~/Companion:/root/Companion` starten.
3. **nord2-02, Debian einrichten (einmalig, in Termux):** `git pull`, dann
   `pkg install proot-distro` und `proot-distro install debian`. Danach
   `proot-distro login debian` (als root, daher kein sudo-Problem) und
   `sh /data/data/com.termux/files/home/Companion/scripts/proot/setup-sensors.sh`.
   Je Sitzung: `proot-distro login debian`, dann
   `cd ~/Companion && . ~/.venvs/companion/bin/activate`.
4. **nord2-02, Kamera:** App „IP Webcam“ installieren, Auflösung 1088×1088
   (Betrieb seit 2026-12-13; die Messungen M1.1 liefen mit 640×480),
   „Server starten“. Die App muss im Vordergrund bleiben bzw. darf nicht von
   der Akku-Optimierung gestoppt werden.
5. **Testaufnahme (nord2-01, Termux):** Text aus
   `docs/bench/referenztext-de.txt` in normalem Abstand vorlesen:
   `PYTHONPATH=src python -m companion.bench mic --duration 45 --save-wav runtime/bench/probe.wav`.
   Diese Datei ist die einzige gespeicherte Rohaufnahme; nach den Messungen
   löschen. Debian liest sie über denselben Checkout.

### Messungen

In Termux mit `PYTHONPATH=src python -m companion.bench …`, in Debian im
Ordner `~/Companion` mit aktivierter Umgebung `python -m companion.bench …`.
Alle Ergebnisse landen im selben `runtime/bench/`:

| # | Wo | Befehl (ohne Präfix) | Erwartung für „reicht“ |
|---|---|---|---|
| 1 | beide, Termux | `info` | Gerät, Temperaturen lesbar? |
| 2 | nord2-01, Termux | `listen --duration 180 --protocol --reference docs/bench/referenztext-de.txt` (Standard small-q8_0, D11): Referenztext in Sätzen vorlesen, kurze Pausen zwischen den Sätzen | `completeness` ≥ 0,98, `max_gap_ms` < 1000, `dropped` = 0, `rtf` p50 < 0,5, `latency_s` p50 < 3, `wer` |
| 3 | nord2-01, Termux | optional: wie 2 mit `--model ~/whisper.cpp/models/ggml-base.bin` bzw. `ggml-small.bin` (vorher mit `build-whisper-cpp.sh base small` laden) | Vergleich |
| 4 | nord2-01, Termux | wie 2, `--duration 600`, frei sprechen und Pausen | stabil, `pending_at_end` = 0 |
| 5 | (entfällt, optional) | Datei-Vergleich: `mic … --save-wav runtime/bench/probe.wav`, dann `stt --backend whisper.cpp …` bzw. in Debian `stt --backend faster-whisper --model small …` | nur bei Bedarf |
| 6 | nord2-02, Debian | `pose --duration 60` (synthetisch, keine Person, ohne Kamera) | Grundlast |
| 7 | nord2-02, Debian | `pose --source http://127.0.0.1:8080/video --duration 120 --protocol --snapshot-every 50`, Person bewegt sich im Bild | `fps` ≥ 8, `person_ratio` hoch |
| 8 | nord2-02, Debian | wie 7 mit `--model runtime/models/pose_landmarker_full.task` | Vergleich lite/full |
| 9 | nord2-02, Debian | wie 7 mit `--duration 1800` | `fps` nach 30 min nicht unter 70 % des Anfangs, Temperatur |

Hinweise:

- `listen` (Messungen 2–4) ist die Live-Kette wie im späteren Sprachmodul:
  Mikrofon → Sprachabschnitte (Energie-VAD) → `whisper-server`, das das
  Modell einmal lädt. Nach dem Laden erscheint „Sprich jetzt“, danach jede
  erkannte Äußerung mit Rechenzeit, RTF, Latenz und Text in der Konsole.
  Nur bei Bedarf: `whisper-server` fehlt → `build-whisper-cpp.sh` erneut
  ausführen (baut ihn jetzt mit). Werden Pausen nicht erkannt (eine einzige
  lange Äußerung) oder leise Sätze verschluckt: `--margin-db` anpassen
  (Standard 12; kleiner = empfindlicher). `noise_dbfs` im Ergebnis zeigt das
  gemessene Grundrauschen. Rohaudio wird nicht gespeichert; Texte nur mit
  `--protocol` (nach der Auswertung löschen).
- Rechenzeit: Whisper rechnet sonst jede Äußerung als 30-s-Fenster (feste
  Grundzeit von ca. 3 s auch für 1 s Sprache). `listen` schickt deshalb je
  Äußerung einen passenden `audio_ctx` und fasst einen Rückstau zu einer
  Anfrage zusammen (`merged` im Protokoll). Geräuschtexte wie „*Klingeln*“
  werden unterdrückt (`-sns`) bzw. als `non_speech` gezählt. Zum Vergleich:
  `--full-ctx`, `--no-coalesce`.
- Kombi-Test auf nord2-02 (Ton von IP Webcam statt eigenem Mikro, Audio in
  der App einschalten, `pkg install ffmpeg`):
  `--command "ffmpeg -loglevel error -i http://127.0.0.1:8080/audio.wav -f s16le -ac 1 -ar 16000 -"`.

- `--protocol` schreibt eine Zeile je Bild nach
  `runtime/bench/pose-<zeit>/protocol.jsonl` (Zeit, Erkennungsdauer, Anzahl
  Personen, sichtbare Punkte, Rahmen, alle 33 Punkte mit Sichtbarkeit).
  `--snapshot-every 50` legt dort jedes 50. Bild mit eingezeichnetem Skelett
  ab (grün = gesehen, orange = geschätzt); das Protokoll enthält dann nur
  diese Bilder. Die Bilder zeigen die Szene: nach
  der Auswertung löschen. Beides kostet etwas Zeit; für reine Leistungswerte
  (Messung 8 und 9) ohne diese Schalter messen.

- Unter Android sind die Temperaturzonen oft gesperrt; dann liefert
  `termux-battery-status` (Termux:API) wenigstens die Akkutemperatur.
- Fehlt beim Import eine `lib….so` (z. B. `libEGL.so.1`, `libgthread-2.0.so.0`): `setup-sensors.sh` erneut starten, es nennt die fehlenden Pakete.
- Mikrofon bleibt bei −120 dBFS → Mikrofon-Berechtigung für Termux erteilen.
- faster-whisper lädt das Modell beim ersten Lauf von Hugging Face (Internet
  nötig, danach lokal zwischengespeichert).

Geprüft vor Auslieferung (Cloud-Container, x86_64, Python 3.13): `pose`
synthetisch und mit Foto mit MediaPipe 1.3.0 (ca. 16 ms je Bild ohne Person),
`mic` mit Testquelle, `info`. Nicht geprüft: Bilder mit Person,
faster-whisper und whisper.cpp mit echtem Modell (Modell-Download aus dem
Container gesperrt) – das leisten die Messungen 3–8.
