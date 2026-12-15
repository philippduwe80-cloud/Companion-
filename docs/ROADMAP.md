# Roadmap

Meilensteine laut CLAUDE.md §10. Jeder Meilenstein muss vollständig, stabil
und geprüft sein, bevor der nächste beginnt.

| Meilenstein | Status |
|---|---|
| M0 – Umgebung | abgeschlossen am 2026-12-08 (siehe docs/reports/M0.md) |
| M1 – Sensorik | in Arbeit: M1a (ohne Tiefe) abgenommen am 2026-12-13 (docs/reports/M1a.md), M1b (Kinect v2 am Tower) in Arbeit |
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

## M1 – Teilschritte

Plan: [Companion – Plan M1 (Sensorik)](https://claude.ai/artifact/619V5Lzfw6zY7fKJWTBuzz),
Entscheidungen D7–D15.

| Schritt | Inhalt | Status |
|---|---|---|
| M1.0 | Entscheidungen D7–D10, Sensorschema, Messskripte, Einrichtungsskripte | erledigt |
| M1.1 | Messung auf den Nord2: Pose-Bildrate, Transkriptionszeit, Mikrofon, Temperatur (docs/TESTING.md) | erledigt (2026-12-11, docs/reports/M1.1-messungen.md, D11) |
| M1.2 | Quellen-Schnittstelle: Mock, Kamera-Stream, PulseAudio-Mikrofon | erledigt (2026-12-11, API.md §3a) |
| M1.3 | Audio-Kette: Pegel, Sprachaktivität, Segmentierung, Transkription | erledigt (geprüft auf nord2-01, 2026-12-12) |
| M1.4 | Bild-Kette 2D: Person, Pose, relative 3D-Haltung | erledigt (2026-12-12, Schritte 1–4 auf nord2-02 geprüft; Ausfalltests 5–6 in der Abnahme M1a) |
| M1.5 | Kalibrierung (Intrinsik), Pixel → Sehstrahl | erledigt (2026-12-12, auf nord2-02 kalibriert und mit `--verify` geprüft, D13) |
| M1.6 | Dashboard (FastAPI, D10, D14) | erledigt (2026-12-13, auf nord2-01 geprüft, TESTING.md Schritte 1–6) |
| M1.7 | Datenschutz-Schalter Kamera/Mikrofon, Aufnahmeanzeige (D15) | erledigt (2026-12-13, auf nord2-01/-02 geprüft, TESTING.md Schritte 1–7) |
| M1.8 | Abnahme M1a, Bericht | erledigt (2026-12-13, M1a abgenommen, docs/reports/M1a.md) |
| M1b | Tower (Ubuntu 24.04), Kinect v2, Tiefe, Punktwolke, 3D-Position, Mikrofonarray | in Arbeit, Teilschritte unten (D17–D22) |

## M1b – Teilschritte

Kamera: Kinect v2 (Xbox One) mit libfreenect2 am Tower, Adapter Modell 1637.
Jeder Schritt bekommt einen eigenen Thread. Danach Abnahme M1.

| Schritt | Inhalt | Status |
|---|---|---|
| M1b.1 | Gerüst ohne Hardware: Entscheidungen D17–D22, `[[cameras]]` (Kennung, Rolle, Bildwinkel, Lage), Kamerakennung in Nachrichten, zeitgestempelte Kameralage, Raumkoordinaten, Zusammenführung (Durchreichen), Uhrzeitabgleich, RGB-D-Mock | in Arbeit |
| M1b.2 | Tower: Ubuntu 24.04 im Dual-Boot (Backup, Schnellstart aus, BitLocker prüfen, BIOS XHCI), Companion als Worker | offen |
| M1b.3 | Kinect v2 mit libfreenect2, schlanke Python-Anbindung, Quelle `kinect2` | offen |
| M1b.4 | Tiefe: Registrierung Farbe/Tiefe, metrische Tiefe, Punktwolke | offen |
| M1b.5 | Kameralage im Raum einmessen (Transformation mit Zeitpunkt) | offen |
| M1b.6 | 3D-Person: Landmarken + Tiefe, Position/Haltung in Raumkoordinaten | offen |
| M1b.7 | Mikrofonarray der Kinect: Pegel, Sprachaktivität, Richtung (whisper bleibt auf nord2-01) | offen |
| M1b.8 | Dashboard: Raumansicht, Tiefe, Person in 3D | offen |
| M1b.9 | Server-Umzug auf den Tower, nord2-01 wird Audio-Worker (D18) | offen |
| – | Abnahme M1, Bericht | offen |

## Offen für M1

- Vorgabe Ronny (2026-12-08): mit minimaler Hardware beginnen; reicht die
  Leistung der Nord2 (Messung M1.1), bleibt das Setup, sonst Tower.
  Ergebnis M1.1: reicht (Pose lite ~8 fps, Transkription ~1 s Latenz).
- Absicherung des Gerätenetzes: erst vor M6 (D16, docs/SECURITY.md).
- Verhältnis eigenes Protokoll ↔ ROS 2 (D4): ROS 2 erst mit M6 (D17).
- Kamera für M1b: Kinect v2 entschieden; Adapter besorgt Ronny.
- Kinect-Mikrofonarray als USB-Audiogerät: Annahme, in M1b.7 prüfen
  (Ersatz ReSpeaker).
