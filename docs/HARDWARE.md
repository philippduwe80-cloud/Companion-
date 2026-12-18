# Hardware

## Aktueller Testaufbau (M1a)

| Knoten | Gerät | System | Rolle | Konfiguration |
|---|---|---|---|---|
| nord2-01 | OnePlus Nord2 5G, 12 GB RAM | Android 13 + Termux, Termux:Boot, Termux:API, Debian (proot) | Server, Mikrofon/Transkription, Dashboard | `config/nord2-01.toml` → `config/local.toml` |
| nord2-02 | OnePlus Nord2 5G, 12 GB RAM | Android 13 + Termux, Termux:Boot, Debian (proot), App „IP Webcam“ | Worker, Kamera/Pose | `config/nord2-02.toml` → `config/local.toml`, `[worker] server_host` = IP von nord2-01 |

Kern, Server und Worker laufen direkt in Termux (Python ≥ 3.11).
Pose-Erkennung (nord2-02) und Dashboard (nord2-01) laufen in Debian-proot
(D7) als Teilprozesse (D12, D14); whisper.cpp läuft nativ in Termux (D11).
Die IP von nord2-01 kann wechseln (DHCP); feste Adresse per Reservierung
im Router empfohlen.

### Hinweise für den Dauerbetrieb auf Android

- Termux:Boot einmal öffnen, damit Android den Autostart erlaubt.
- Akku-Optimierung für Termux und Termux:Boot deaktivieren, sonst friert
  Android den Prozess im Standby ein. Der Autostart setzt `termux-wake-lock`.
- WLAN im Standby aktiv lassen; feste IP für nord2-01 per DHCP-Reservierung.
- Dauerbetrieb am Ladegerät: Akku auf Aufquellen prüfen; wenn möglich
  Ladebegrenzung (z. B. 80 %) nutzen.

## Rollen in M1a (D8)

| Knoten | Sensor | Verarbeitung |
|---|---|---|
| nord2-01 | Mikrofon über PulseAudio in Termux (`module-sles-source`) | Pegel, Sprachaktivität, Transkription (whisper.cpp in Termux oder faster-whisper in Debian-proot); Server; Dashboard (Debian-proot, D10) |
| nord2-02 | Handykamera über App „IP Webcam“ (MJPEG, 1088×1088) | Personen-/Pose-Erkennung mit MediaPipe in Debian-proot |
| drittes Nord2 | – | Reserve |

Grenzen der Handys: kein Tiefensensor, keine Richtungserkennung beim
Mikrofon (Android liefert nur Mono/Stereo), keine USB-Webcam ohne Root,
Rechnen nur auf der CPU (GPU/KI-Einheit in proot nicht nutzbar). Dauerlast
führt zu Drosselung; das misst M1.1.

## Kandidaten für M1b (D9)

| Gerät | Tiefe | Anschluss/Treiber | Hinweis |
|---|---|---|---|
| Orbbec Gemini 2 | Stereo, metrisch | USB 3, Orbbec SDK 2 / ROS-2-Wrapper | Zielhardware laut §4, ca. 445 € (Stand 12/2026) |
| Kinect v1 (Xbox 360) | Structured Light, 640×480 | USB 2, `libfreenect` (Ubuntu-Paket) | vorhanden? braucht Netzteil-Adapter; 4 Mikrofone |
| Kinect v2 (Xbox One) | Lichtlaufzeit, 512×424, 0,5–4,5 m | USB 3, `libfreenect2` (nicht mehr aktiv gepflegt) | vorhanden? braucht Netzteil-Adapter; 4 Mikrofone |
| ReSpeaker Mic Array v2.0 | – | USB-Audio, 4 Mikrofone, Richtung | ca. 70 €, falls Kinect-Mikrofone nicht reichen |

Alle laufen nur an einem Linux-Rechner (Tower, USB 3 vorhanden), nicht an
Android ohne Root.

## Weitere verfügbare Geräte

| Gerät | Anzahl | Hinweis |
|---|---|---|
| OnePlus Nord2 5G | 3 (1 ohne Touch, 1 ohne Display) | MediaTek Dimensity 1200; Linux nativ kaum unterstützt → Android + Termux |
| OnePlus 3T | 2 (ohne Display) | Snapdragon 821; postmarketOS (Mainline-Kernel) möglich, Installation per fastboot |
| Tower | 1 | untere Mittelklasse-GPU ohne KI-Beschleunigung; vorgesehen für Ubuntu 24.04, ROS 2, Docker; Dual-Boot Windows 10 + Ubuntu 24.04.5 seit 2026-12-18 (Rechner `tower`), Anleitung [setup/tower-ubuntu.md](setup/tower-ubuntu.md) |

## Zielhardware (CLAUDE.md §4)

RGB-D-Kamera (bevorzugt Orbbec Gemini 2, USB 3), Mehrkanal-Mikrofonarray,
zentraler Linux-Rechner mit 64–128 GB RAM und NVIDIA-GPU ≥ 16 GB VRAM.
Keines der aktuellen Geräte erfüllt die Rechner-Anforderung; die Software
bleibt GPU-unabhängig lauffähig.
