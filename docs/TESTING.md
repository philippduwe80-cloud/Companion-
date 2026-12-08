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

## Aufbau

| Datei | Prüft |
|---|---|
| `test_config.py` | mitgelieferte Konfigurationen, Standardwerte, Umgebungs-Overrides, Fehlermeldungen |
| `test_logging.py` | Logging ohne stdout, Rotation der Logdatei, Übergabe der `[logging]`-Werte durch die CLI, Meldungen von `run-forever.sh` (Absturz, Neustart, Konfigurationsfehler) |
| `test_bus.py` | Event-Validierung, Verteilung inkl. Wildcard, kein Blockieren bei vollen Queues |
| `test_supervisor.py` | Neustart mit Backoff, Abschalten nach 5 Fehlern, Abbruch hängender Module |
| `test_protocol.py` | Kodierung, Pflichtfelder, Versionsprüfung, altes Format wird abgewiesen |
| `test_registry_tasks.py` | Registrierung, Ersetzen alter Verbindungen, Aufgaben-Zustände |
| `test_network.py` | Server und Worker über localhost: Aufgaben, Ereignisse, Reconnect nach Server-Neustart, Server noch nicht da, halb offene Verbindung (beidseitig), Fehlertoleranz |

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
