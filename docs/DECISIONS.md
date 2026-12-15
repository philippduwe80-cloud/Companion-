# Entscheidungen

Format: Datum – Entscheidung – Begründung – Folgen. Neue Einträge oben.

## 2026-12-15 – D22: Mehrkamera in M1b vorbereiten, Fusion später
M1b arbeitet mit einer Kamera (Kinect v2 am Tower), bereitet aber mehrere
Kameras vor: (1) Kamerakennung und Rolle `main`/`sub` je Kamera in
`[[cameras]]`, (2) Kamerakennung `camera` in jeder Bildnachricht,
(3) Bildwinkel und Lage je Kamera in der Konfiguration, (4) eine
Zusammenführungsstufe (Server-Modul `fusion`) zwischen Erkennung und
Weltmodell, die bei einer Kamera nur durchreicht (`spatial.person`,
`spatial.presence` mit `fused: false`), (5) Uhrzeitabgleich zwischen den
Geräten mit Prüfung des Versatzes (D21).
*Begründung:* Spätere Kameras (z. B. Kinect v1/v2 an weiteren Geräten,
Nord2) sollen ohne Umbau der Nachrichten andocken; die eigentliche Fusion
lohnt erst mit der zweiten Kamera.
*Folgen:* Die Fusion mehrerer Kameras selbst ist nicht Teil von M1b.
Höchstens eine `main`-Kamera je Gerät; mehrere im Netz meldet der Server als
Warnung. Ohne `[[cameras]]` gilt eine Standardkamera `camera` (Stand M1a).
*Entschieden von:* Ronny (2026-12-15).

## 2026-12-15 – D21: Uhrzeitabgleich über die Heartbeats, Grenze 0,1 s
Companion stellt keine Uhren (das machen Android-Netzzeit bzw. NTP), misst
aber den Versatz jedes Workers zum Server wie NTP über Heartbeat und
`heartbeat_ack` (neues Feld `received_at`). Der Worker meldet seine beste
Schätzung im nächsten Heartbeat (`clock`), der Server prüft sie gegen
`[server] max_clock_offset` (Standard 0,1 s), warnt und meldet
`clock.offset` bei jedem Wechsel zwischen „in Ordnung“ und „zu groß“. Die
Zusammenführung rechnet Aufnahmezeiten in Server-Zeit um.
*Begründung:* Ohne gemeinsame Zeitbasis lassen sich Beobachtungen
mehrerer Geräte nicht zuordnen; Uhren zu stellen braucht unter Android Root.
*Folgen:* Rückwärtskompatibel innerhalb Protokoll v1 (zusätzliche Felder).
Genauigkeit höchstens halbe Laufzeit im WLAN (einige ms bis einige 10 ms).

## 2026-12-15 – D20: Positionen in Raumkoordinaten, Kameralage zeitgestempelt
Alle Positionen werden in Raumkoordinaten geführt (Meter, x/y waagerecht,
z nach oben). Die Lage jeder Kamera ist eine Transformation mit Zeitpunkt
`valid_from` (tf2-artig, `companion.spatial.transform`), auch wenn sie
konstant ist. Die Bild-Kette meldet Kamerakoordinaten; die Zusammenführung
rechnet mit der Lage zum Aufnahmezeitpunkt in Raumkoordinaten um.
*Begründung:* Weltmodell und Raumgedächtnis (M2) brauchen einen festen
Bezug; wird eine Kamera verschoben, bleiben alte Beobachtungen richtig.
*Folgen:* Lage zunächst in `[[cameras]]` (`position`, `orientation`,
`pose_since`), Einmessung in M1b.5. Ohne Lage bleibt `position` leer und
`position_status` `unknown`.
*Entschieden von:* Ronny (2026-12-15).

## 2026-12-15 – D19: Ein Companion-Prozess je Gerät, Teilprozesse je Sensor
Auf jedem Gerät läuft ein Companion-Prozess (Server oder Worker). Er startet
und überwacht Teilprozesse: je Kamera einen (Kamera, Tiefe, Pose, 3D), einen
für das Mikrofonarray und das Dashboard (wie D12, D14). Spracherkennung
(whisper) bleibt auf nord2-01; das Kinect-Array am Tower liefert nur Pegel,
Sprachaktivität und Richtung.
*Begründung:* Ein Absturz oder Neustart einer Kamera reißt die anderen
Dienste nicht mit; schwere Pakete laufen getrennt vom Kern.
*Folgen:* `[[cameras]]` mit `source` je Kamera; der Worker startet je Kamera
einen Bild-Dienst (`vision-<kamera>`). Der Datenschutz-Schalter Kamera
schaltet alle Kameras eines Geräts.
*Entschieden von:* Ronny (2026-12-15).

## 2026-12-15 – D18: Tower zunächst Worker, Server-Umzug am Ende von M1b
In M1b startet der Tower als Worker am Server nord2-01. Als letzter Schritt
(M1b.9) zieht der Server auf den Tower; nord2-01 wird Audio-Worker.
*Begründung:* Der abgenommene M1a-Stand bleibt während M1b lauffähig; ab
M2 braucht der Zentralknoten Datenbank, LLM und Safety, dafür reicht ein
Handy nicht.
*Entschieden von:* Ronny (2026-12-15).

## 2026-12-15 – D17: ROS 2 erst mit M6
In M1b kein ROS 2. Der Tower spricht das bestehende Protokoll (D4); die
Kinect v2 wird über eine schlanke Python-Anbindung an libfreenect2
angeschlossen. ROS 2 kommt mit den Aktoren (M6).
*Begründung:* ROS 2 bringt in M1b keinen Nutzen, der den Aufwand rechtfertigt;
das eigene Protokoll ist getestet und läuft auch auf den Handys.
*Folgen:* Beantwortet die offene Frage aus D4 für M1b. Die Nachrichten
(Zeitstempel, Quelle, Schema-Version, Kamerakennung, Raumkoordinaten,
zeitgestempelte Lagen) sind so gebaut, dass eine spätere ROS-2-Brücke sie
abbilden kann.
*Entschieden von:* Ronny (2026-12-15).

## 2026-12-13 – D16: Absicherung des Gerätenetzes erst vor den Aktoren (M6)
M1a wird ohne Authentifizierung und Verschlüsselung im Gerätenetz
abgenommen. Gemeinsamer Schlüssel bzw. TLS kommt spätestens vor M6.
*Begründung:* Bis M6 gibt es keine Aktoren; die Handys laufen im
vertrauenswürdigen Heimnetz. Die Abnahme M1a soll prüfen, nicht neue
Funktionen bringen.
*Folgen:* Bekannte Grenze in docs/SECURITY.md und im Bericht M1a: Jeder im
WLAN kann sich als Worker anmelden, Ereignisse einspeisen und (ohne
Dashboard-Token) Transkripte lesen. Ersetzt die frühere Vorgabe „vor
Sensorik (M1)“ in docs/SECURITY.md.
*Entschieden von:* Ronny (2026-12-13).

## 2026-12-13 – D15: Datenschutz-Schalter im Server, schaltbar per Befehl und Dashboard
Der Server führt je Sensortyp (`camera`, `microphone`) einen Schalter und
speichert ihn in `runtime/privacy.json`. Geschaltet wird mit
`companion privacy <camera|microphone|all> <on|off>` in Termux auf nord2-01
(schreibt die Datei, der Server prüft sie jede Sekunde) oder im Dashboard,
aber nur, wenn ein Token gesetzt ist. Das Dashboard schickt den Wunsch als
JSON-Zeile auf stdout an den Server zurück (Rückweg zu D14). Der Server
schickt den Stand als Aufgabe `privacy.set` an alle Worker, beim Verbinden
sofort; der Worker speichert ihn ebenfalls in `runtime/privacy.json`.
„Aus“ heißt: Mikrofon: `parec` beendet und `module-sles-source` entladen,
damit Android das Mikrofon freigibt (whisper-server bleibt geladen).
Kamera: Bild-Dienst (Teilprozess, D12) beendet.
*Begründung:* Ein Ort für den Zustand, keine Protokolländerung (Aufgaben
gibt es seit M0), kein zusätzlicher Port. Datei statt Socket: der Befehl
wirkt auch, wenn der Server gerade nicht läuft, und der Zustand übersteht
Neustarts. Ohne Token könnte jeder im WLAN schalten, daher dann nur Anzeige.
*Folgen:* Ausgeschaltet bleibt ausgeschaltet, auch nach Neustart und ohne
Serververbindung. Eine unlesbare Datei gilt als „alles aus“ (sicherer
Zustand). Grenze: Die App IP Webcam hält die Kamera weiter offen; Termux
kann sie ohne Root nicht beenden. Ganz aus ist die Kamera nur, wenn IP
Webcam von Hand gestoppt wird. Der Befehl schaltet nur auf dem Server-Knoten.
*Entschieden von:* Ronny (2026-12-13; Dashboard + Befehl, Vorschläge zu
„aus“, Neustart, Worker-Gedächtnis und Anzeige bestätigt).

## 2026-12-12 – D14: Dashboard als Teilprozess des Servers, Daten über stdin
Das Dashboard (`python -m companion.dashboard`, FastAPI/uvicorn) läuft in
Debian-proot auf nord2-01. Der Server in Termux startet es als Teilprozess
(Modul `dashboard`, wie der Bild-Dienst in D12) und schreibt eine
Momentaufnahme (Knoten, Module) alle 2 s sowie jedes Bus-Ereignis als
JSON-Zeile in dessen stdin. Der Browser bekommt den Zustand per
Server-Sent Events. Standard: Port 8000 im WLAN, nur Anzeige, optionales
Token (`[dashboard] token`).
*Begründung:* FastAPI läuft nicht in Termux (D7, D10). Über stdin braucht
es weder einen zweiten Port noch eine Änderung des Worker-Protokolls; Start,
Neustart und Ende hängen am Server (Termux:Boot, `scripts/stop.sh`). SSE
braucht keine weiteren Pakete (keine WebSockets) und keinen Build-Schritt
im Browser.
*Folgen:* Neue Abhängigkeiten nur im Extra `dashboard`: `fastapi`
(MIT), `uvicorn` (BSD-3) mit `starlette` (BSD-3) und `pydantic` (MIT);
`httpx` (BSD-3) nur für Tests (`dev`). Startet der Server neu, beginnt das
Dashboard leer (Transkripte nur im Speicher, nie gespeichert). Ohne Token
können alle im WLAN Transkripte lesen (SECURITY.md).
Ein lokaler Feed-Port (127.0.0.1) bleibt als spätere Erweiterung möglich
(z. B. Dashboard auf dem Tower); das Dashboard liest dann von einem Socket.
*Entschieden von:* Ronny (2026-12-12; stdin statt eigenem Port, Port im WLAN
8000 nur lesend mit optionalem Token, Anzeige vorerst am Handy).

## 2026-12-12 – D13: Kalibrierung als Datei, Sensorschema unverändert
Die Kamera wird mit einem gedruckten Schachbrett (9×6 Innenecken, 25 mm)
in der Betriebsauflösung von IP Webcam (640×480) kalibriert; das Ergebnis
liegt als `runtime/calibration/<sensor>.json` auf dem Kameraknoten.
`vision.pose` bleibt unverändert (Pixel bzw. 0…1-Koordinaten); Sehstrahlen
und Raumpunkte berechnet `perception/camera_model.py` erst, wenn mit M1b
Tiefe dazukommt.
*Begründung:* Ohne Tiefe ist ein Sehstrahl allein für M1a nicht nutzbar;
ein stabiles Schema vermeidet eine Versionsänderung ohne Nutzen. Die
Kalibrierung lässt sich mit `--verify` (Abstand zum Brett) nachprüfen.
*Folgen:* Neue Kalibrierung nötig bei anderer Auflösung oder anderem Handy;
Autofokus kann die Werte leicht verschieben.
*Nachtrag 2026-12-13:* Betriebsauflösung von IP Webcam ist jetzt 1088×1088
(Ronny); Kalibrierung und `[vision] width` (nord2-02) passen dazu.
*Entschieden von:* Ronny (2026-12-12).

## 2026-12-12 – D12: Bild-Dienst als Teilprozess des Termux-Workers
Der Worker auf nord2-02 läuft weiter in Termux (Termux:Boot, Reconnect) und
startet den Bild-Dienst `python -m companion.perception` per
`proot-distro login debian --` als Teilprozess. Der Bild-Dienst schreibt
Sensordaten als JSON-Zeilen auf stdout, der Worker leitet sie mit
`send_event` an den Server weiter.
*Begründung:* Ein Verbindungsweg zum Server und ein Startweg (Termux:Boot)
für alle Worker; MediaPipe bleibt in Debian (D7), ohne zweiten Worker oder
eigenes Netzprotokoll. Der Teilprozess ist allein startbar und testbar.
*Folgen:* Neustart mit Backoff und Beenden der ganzen Prozessgruppe in
`device/bridge.py`; ohne Serververbindung werden Bilddaten verworfen.
Alternative (eigener Worker in Debian) bleibt möglich.
*Entschieden von:* Ronny (2026-12-12, nach Prüfung auf nord2-02 und Merge von PR #6).

## 2026-12-11 – D11: Spracherkennung whisper.cpp small-q8_0 als lokaler Dienst
Transkription (Deutsch) mit whisper.cpp, Modell `ggml-small-q8_0.bin`
(int8-quantisiert), als `whisper-server` auf 127.0.0.1 mit 4 Threads; der
Encoder-Kontext wird je Äußerung an die Länge angepasst (`audio_ctx`).
*Begründung:* Live-Messung M1.1 auf dem Nord2 (`bench listen`, 4 Threads):
small-q8_0 RTF ≈ 0,2, Latenz 0,5–1,9 s, Referenzsätze praktisch fehlerfrei
(WER 0,11 inkl. Zählen am Anfang); small (f16) gleich gut, aber RTF 0,73 und
5–12 s Latenz; base schnell, aber viele Fehler („Bergbank“, „Lübeln“). Ohne
angepassten `audio_ctx` kostet jede Äußerung ca. 3 s fest (30-s-Fenster).
whisper.cpp läuft nativ in Termux, braucht kein Debian-proot.
*Folgen:* `bench listen` und `build-whisper-cpp.sh` nutzen small-q8_0 als
Standard. faster-whisper bleibt als Vergleich (Tower). Silero VAD statt des
Energie-VAD offen (M1.2). Tonquelle IP Webcam (Kombi-Test nord2-02) hatte bis
5 s Anlauf und einmal 10 s Hänger; Ziel bleibt das eigene Mikrofon (D8).
*Entschieden von:* Ronny (2026-12-11).

## 2026-12-08 – D10: Dashboard mit FastAPI, in Debian-proot
Das M1-Dashboard wird gleich mit FastAPI gebaut (CLAUDE.md §6), nicht
übergangsweise mit der Standardbibliothek.
*Begründung:* Wunsch Ronny („gern gleich richtig“); spart einen späteren Umbau.
*Folgen:* FastAPI braucht pydantic-core, das unter Termux nur schwer baubar
ist. Das Dashboard läuft daher auf nord2-01 in Debian-proot (D7) und liest die
Daten vom Server-Knoten. Das Extra `dashboard` kommt mit M1.6.
*Entschieden von:* Ronny (2026-12-08).

## 2026-12-08 – D9: M1 in zwei Stufen
M1a: Sensorik mit vorhandener Hardware (Handykamera, 2D-Pose, Mikrofon,
Sprachaktivität, Transkription Deutsch). M1b: RGB-D-Kamera am Tower (metrische
Tiefe, Punktwolke, 3D-Personenposition, Mikrofonarray mit Richtung).
*Begründung:* Die Nord2 haben keinen Tiefensensor; das M1-Ziel
„3D-Personenposition“ ist nur mit RGB-D erreichbar. M1a lässt sich ohne Kauf
beginnen.
*Folgen:* M1 gilt erst nach M1b als abgenommen. Kamera für M1b offen:
Orbbec Gemini 2 oder eine vorhandene Kinect (Treiber austauschbar).
Transkription vorerst nur Deutsch.
*Entschieden von:* Ronny (2026-12-08).

## 2026-12-08 – D8: Sensorpfad in M1a
Kamera: Handykamera auf nord2-02 über die App „IP Webcam“ (MJPEG über HTTP,
proprietär, kostenlos), Auswertung auf demselben Gerät. Mikrofon: nord2-01
über PulseAudio in Termux (`module-sles-source`, `parec`). Über das Netz gehen
nur strukturierte Sensordaten (Schema in docs/API.md), nie Bilder oder Audio.
*Begründung:* Android gibt ohne Root weder `/dev/video` (USB-Webcam) noch
einen Audiostrom an Termux; die gewählten Wege funktionieren ohne Root.
Auswertung am Gerät spart WLAN und erfüllt „kein Rohvideo speichern“ (§8).
*Folgen:* Kamerahandy braucht Display für die App-Einrichtung. Rollen:
nord2-01 Server + Audio, nord2-02 Kamera; Kameraposition bleibt in der
Entwicklung variabel.
*Entschieden von:* Ronny (2026-12-08, inkl. proprietärer Kamera-App).

## 2026-12-08 – D7: Laufzeitpakete für Sensormodule in Debian-proot
Der Kern (Protokoll, Server, Worker, Konfiguration) bleibt bei der
Standardbibliothek (D5). Sensormodule dürfen Fremdpakete nutzen; sie sind
optionale Extras in `pyproject.toml` (`perception`: MediaPipe, numpy/OpenCV;
`voice`: faster-whisper) und laufen in Debian-proot bzw. später auf dem Tower.
whisper.cpp wird nativ in Termux gebaut und als Programm aufgerufen.
*Begründung:* Für MediaPipe und onnxruntime gibt es keine Termux-Pakete;
Debian-proot (glibc, aarch64) nutzt die normalen Linux-Wheels von PyPI.
MediaPipe und das mitgelieferte OpenCV brauchen dort zusätzlich EGL/GL-, glib- und X11-Bibliotheken (Liste in `setup-sensors.sh`).
*Folgen:* Sensormodule importieren Fremdpakete erst bei Bedarf; der Kern und
alle Tests laufen weiter ohne sie. Einrichtung: `scripts/proot/setup-sensors.sh`.
Es gibt nur einen Checkout (in Termux); Debian-proot nutzt ihn über
`/data/data/com.termux/files/home` (Verweis `~/Companion`) und hat nur ein
eigenes venv (Wunsch Ronny, 2026-12-09).
Bei Problemen in proot wird umgezogen (Tower).
*Entschieden von:* Ronny (2026-12-08, vorläufig).

## 2026-12-08 – D6: boot.log nur für den Supervisor, App-Log rotierend
Im Termux:Boot-Betrieb schreibt die App nicht auf stdout
(`COMPANION_LOG_STDOUT=false`), sondern nur in die rotierende Datei
`logs/companion-<id>.log`. `logs/boot.log` enthält nur Start-, Neustart- und
Absturzmeldungen von `run-forever.sh` sowie Tracebacks vor der
Logging-Einrichtung. `logs/supervisor.log` entfällt.
*Begründung:* `boot.log` wächst sonst unbegrenzt, weil die Shell-Umleitung
nicht rotiert, und jede App-Zeile stünde doppelt auf dem Gerät.
*Folgen:* `boot.log` wächst nur um wenige Zeilen je Neustart. Rotation über
`[logging] max_bytes` und `backup_count`.
*Entschieden von:* Ronny (2026-12-08).

## 2026-12-07 – D5: Keine Laufzeitabhängigkeiten in M0
Nur Python-Standardbibliothek (asyncio, tomllib, logging). Tests mit pytest,
Lint mit ruff (nur Entwicklung).
*Begründung:* läuft unverändert unter Termux auf aarch64, keine
Kompilierprobleme auf Android, CLAUDE.md §9.2.
*Folgen:* Kein pytest-asyncio; Tests nutzen `asyncio.run` über eine Fixture.

## 2026-12-07 – D4: Eigenes TCP/JSON-Zeilenprotokoll für das Gerätenetz
Statt ROS 2 oder eines Message-Brokers.
*Begründung:* ROS 2 und Docker laufen unter Termux nicht (siehe D2); das
Protokoll ist klein, versioniert (`schema_version`) und vollständig getestet.
*Folgen:* Wenn ROS 2 auf dem Tower kommt, transportiert ROS 2 die Sensordaten
(CLAUDE.md §7); dieses Protokoll bleibt für leichte Worker (Smartphones) oder
wird über eine Brücke angebunden. Entscheidung dazu in M1b (Tower).

## 2026-12-07 – D3: Ein Paket, Rolle per Konfiguration
Server und Worker sind zwei Rollen desselben Pakets `companion`; die frühere
Trennung `server/` und `client/` entfällt.
*Begründung:* Protokoll und Konfiguration existieren nur einmal, Versionen
können nicht auseinanderlaufen. Entspricht der Ordnerstruktur aus CLAUDE.md.
*Entschieden von:* Ronny (2026-12-07).

## 2026-12-07 – D2: ROS 2 und Docker später auf dem Tower
M0 läuft rein in Python auf den OnePlus Nord2 (Termux). ROS 2 Jazzy und Docker
werden auf dem Tower (Ubuntu 24.04) eingerichtet, sobald er zentraler Knoten
wird. Für Entwicklung/CI gibt es bereits Dockerfile und docker-compose.yml.
*Begründung:* Termux bietet kein Docker (Root nötig) und ROS 2 nur
eingeschränkt über proot. Die Smartphones sind vorerst Testgeräte und
übernehmen später einfache Aufgaben.
*Entschieden von:* Ronny (2026-12-07).

## 2026-12-07 – D1: Zielplattform zentraler Rechner: Ubuntu 24.04 LTS
Für den späteren zentralen Rechner (Tower) Ubuntu 24.04 statt Debian.
*Begründung:* ROS 2 Jazzy hat dort Tier-1-Unterstützung mit fertigen Paketen;
Orbbec-SDK, NVIDIA-Treiber und Docker sind dort am einfachsten. Auf
Worker-Geräten ist jede Linux-Umgebung mit Python ≥ 3.11 ausreichend.
