# Changelog

Format angelehnt an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/).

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
