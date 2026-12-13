# Abschlussbericht M1a – Sensorik mit vorhandener Hardware

Stand 2026-12-13, Version 0.2.0. **Status: abgenommen** (Ronny, 2026-12-13,
nach docs/TESTING.md, Abschnitt „Abnahme M1a“).

M1 ist nach D9 zweigeteilt. Dieser Bericht schließt **M1a** ab (zwei Nord2,
keine Tiefe). **M1 als Ganzes ist erst nach M1b abgenommen** (RGB-D-Kamera
am Tower).

## Ergebnis

Companion sieht und hört auf zwei OnePlus Nord2 ohne Zusatzhardware:
- nord2-02 erkennt Personen und ihre Haltung (33 Pose-Punkte, relative
  3D-Haltung in Metern um die Hüfte) aus der Handykamera (IP Webcam,
  1088×1088) mit ca. 7,1 Bildern/s, Erkennung im Mittel ca. 87 ms
  (2026-12-13; M1.1: 7,8 fps bei 640×480);
- nord2-01 misst Pegel und Sprachaktivität und schreibt Deutsch lokal mit
  ca. 1–2 s Verzögerung mit (whisper.cpp small-q8_0);
- ein Browser-Dashboard auf nord2-01 zeigt Knoten, Sensoren mit
  Aufnahmeanzeige, Pegel, Transkripte und die Pose als Strichfigur;
- Kamera und Mikrofon sind per Befehl und Dashboard abschaltbar; der
  Zustand übersteht Neustarts.

Über das Netz gehen nur strukturierte Sensordaten, nie Bild oder Ton.
Es gibt keine Aktoren und keine proaktiven Dialoge (M1-Vorgabe).

## Umgesetzt

| Schritt | Inhalt | Entscheidungen |
|---|---|---|
| M1.0 | Sensorschema v1, Messskripte, Einrichtungsskripte | D7–D10 |
| M1.1 | Messungen auf den Nord2 (docs/reports/M1.1-messungen.md) | D11 |
| M1.2 | Quellen-Schnittstelle: Mock, Kamera-Stream, PulseAudio | – |
| M1.3 | Audio-Kette: Pegel, VAD, Segmentierung, Transkription, Selbstheilung bei Android-Stummschaltung | D11 |
| M1.4 | Bild-Kette: Person, Pose, relative 3D-Haltung; Bild-Dienst als Teilprozess des Workers | D12 |
| M1.5 | Kalibrierung (Intrinsik), Pixel → Sehstrahl, Tiefe → Raumpunkt vorbereitet | D13 |
| M1.6 | Dashboard (FastAPI) als Teilprozess des Servers | D10, D14 |
| M1.7 | Datenschutz-Schalter Kamera/Mikrofon, Aufnahmeanzeige | D15 |

## Geprüft

| Prüfung | Ergebnis |
|---|---|
| pytest im Cloud-Container (Python 3.13, x86_64, mit FastAPI und OpenCV) | 303/303 bestanden (2026-12-13) |
| ruff check / format | sauber |
| CI (Python 3.11–3.14, Docker Compose) | bestanden (PR #10) |
| Einzelprüfungen M1.3–M1.7 auf den Nord2 (TESTING.md) | bestanden (Ronny, 2026-12-12/13) |
| pytest auf nord2-01 / nord2-02 (Termux, Python 3.14) | je 292 bestanden, 11 übersprungen (OpenCV/numpy/FastAPI nur in Debian), 2026-12-13 |
| Dashboard- und OpenCV-Tests in Debian-proot (Python 3.13) | nord2-02: 60/60 (Bench, Kalibrierung, Quellen); nord2-01: 35/35 (Dashboard), 1 Warnung (Starlette empfiehlt `httpx2` statt `httpx` im TestClient, nur Tests betroffen), 2026-12-13 |
| Bild und Ton gleichzeitig im Dashboard (Strichfigur und Transkripte) | bestanden (Ronny, 2026-12-13) |
| Autostart beider Handys mit allen Diensten | bestanden (Ronny, 2026-12-13) |
| Ausfall Kamera-App, Server, Worker, WLAN (u. a. M1.4 Schritte 5–6) | bestanden, Wiederverbindung ohne Eingriff (Ronny, 2026-12-13) |
| Schalter-Kurzprobe | bestanden (Ronny, 2026-12-13) |
| Dauerlauf 1 h: Bildrate, Transkription, Speicher, keine Neustarts | keine unerwarteten Fehler im Log; Pose nach ca. 2 h Betrieb 7,1 fps; Speicher stabil, Transkripte am Ende so schnell wie am Anfang (Ronny, 2026-12-13) |
| Keine Bild-/Tondateien gespeichert | bestanden (Ronny, 2026-12-13) |

## Abweichungen vom M1-Ziel (kommen mit M1b)

| M1-Ziel (CLAUDE.md §10) | Stand M1a |
|---|---|
| RGB-D, RGB-/Depth-Sync, metrische Tiefe, Punktwolken | fehlt: Nord2 haben keinen Tiefensensor |
| 3D-Personenposition im Raum | fehlt; Haltung nur relativ zur Hüfte, Position im Bild als Sehstrahl |
| Kalibrierung | Intrinsik der Handykamera; Tiefe/Extrinsik mit M1b |
| Mikrofon mit Richtung, Mehrkanal | fehlt: Android liefert nur Mono/Stereo |
| ROS 2 (§7) | eigenes Protokoll (D4); Verhältnis zu ROS 2 mit M1b klären |

## Bekannte Grenzen

- **Gerätenetz ohne Authentifizierung und Verschlüsselung** (docs/SECURITY.md).
  Betrieb nur im vertrauenswürdigen Heimnetz; Absicherung erst vor den
  Aktoren (M6, D16).
- Kamera „aus“ beendet den Bild-Dienst, aber IP Webcam hält die Kamera offen
  (ohne Root nicht abschaltbar, D15).
- Pose-Rate ca. 7,1 fps bei 1088×1088 (M1.1: 7,8 fps bei 640×480), unter
  dem Ziel 8 fps; Temperatur in proot nicht
  lesbar, Drosselung nur über die Bildrate erkennbar.
- IP-Webcam-Ton wird nicht genutzt (Anlauf ~5 s, Hänger); Ton nur von
  nord2-01.
- Transkription nur Deutsch (D9); Transkripte nur im Speicher.
- Registry, Aufgaben und Transkripte nach Server-Neustart leer; Aufgaben
  werden bei Verbindungsverlust nicht neu vergeben.
- Rechenpakete laufen in Debian-proot (D7), was Start und Fehlersuche
  verlängert.

## Offene Punkte für M1b

Nächster Schritt laut Projektregel in einem eigenen Thread: M1b.

1. Kamera wählen: Orbbec Gemini 2 oder vorhandene Kinect (D9), Budget.
2. Tower: Ubuntu 24.04, ROS 2 Jazzy, Docker (D2); RAM und Termin offen.
3. Mikrofonarray mit Richtung (Kinect-Array oder ReSpeaker).
4. Verhältnis eigenes Protokoll ↔ ROS 2 (D4).
5. Prometheus/Grafana (§6) weiterhin nicht eingerichtet.
