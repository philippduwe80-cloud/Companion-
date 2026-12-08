# Entscheidungen

Format: Datum – Entscheidung – Begründung – Folgen. Neue Einträge oben.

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
wird über eine Brücke angebunden. Entscheidung dazu in M1.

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
