# Roadmap

Meilensteine laut CLAUDE.md §10. Jeder Meilenstein muss vollständig, stabil
und geprüft sein, bevor der nächste beginnt.

| Meilenstein | Status |
|---|---|
| M0 – Umgebung | abgeschlossen am 2026-12-08 (siehe docs/reports/M0.md) |
| M1 – Sensorik | offen |
| M2 – Raum/Objektgedächtnis | offen |
| M3 – Tätigkeiten/Situationen | offen |
| M4 – Dialog | offen |
| M5 – Proaktivität | offen |
| M6 – Aktoren | offen |
| M7 – Aufgabenplanung | offen |

## M0 – Teilschritte

| Schritt | Inhalt | Status |
|---|---|---|
| M0.1 | Paketstruktur, Ordner nach CLAUDE.md | erledigt |
| M0.2 | Protokoll v1, Fehlerbehebung | erledigt |
| M0.3 | Reconnect, Heartbeat-Timeout, Autostart | erledigt |
| M0.4 | Konfiguration, Logging | erledigt |
| M0.5 | pytest, ruff, CI | erledigt |
| M0.6 | Termux-Skripte, Docker Compose | erledigt |
| M0.7 | Dokumentation, Abschlussbericht | erledigt |
| – | Manuelle Prüfung auf nord2-01/-02 | erledigt (2026-12-08) |

## Vorbereitung M1 (zu klären)

- Vorgabe Ronny (2026-12-08): mit minimaler Hardware beginnen. Reicht die
  Rechenleistung der Nord2 für die ersten Aufgaben (Bilderkennung, Audio),
  bleibt das bisherige Setup; sonst Umstieg auf den Tower. Zu Beginn von M1
  daher Leistung auf den Nord2 messen (z. B. Pose-Erkennung, VAD,
  Transkription mit kleinem Whisper-Modell).
- Tower als zentraler Knoten mit Ubuntu 24.04, ROS 2 Jazzy, Docker (D2).
- Rolle der Smartphones in M1 (z. B. Mikrofon/Sprachaktivität als Worker).
- Absicherung des Gerätenetzes (docs/SECURITY.md).
- Verhältnis eigenes Protokoll ↔ ROS 2 (D4).
