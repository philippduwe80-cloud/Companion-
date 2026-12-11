# Hardware

## Aktueller Testaufbau (M0)

| Knoten | Gerät | System | Rolle | Konfiguration |
|---|---|---|---|---|
| nord2-01 | OnePlus Nord2 5G, 12 GB RAM | Android + Termux, Termux:Boot, Debian (proot) | Server (zentraler Knoten) | `config/nord2-01.toml`, IP 192.168.2.101 |
| nord2-02 | OnePlus Nord2 5G, 12 GB RAM | Android + Termux | Worker | `config/nord2-02.toml` |

Companion läuft direkt in Termux (Python ≥ 3.11); Debian/proot ist dafür nicht
nötig.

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
| nord2-02 | Handykamera über App „IP Webcam“ (MJPEG, 640×480) | Personen-/Pose-Erkennung mit MediaPipe in Debian-proot |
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
| Tower | 1 | untere Mittelklasse-GPU ohne KI-Beschleunigung; vorgesehen für Ubuntu 24.04, ROS 2, Docker |

## Zielhardware (CLAUDE.md §4)

RGB-D-Kamera (bevorzugt Orbbec Gemini 2, USB 3), Mehrkanal-Mikrofonarray,
zentraler Linux-Rechner mit 64–128 GB RAM und NVIDIA-GPU ≥ 16 GB VRAM.
Keines der aktuellen Geräte erfüllt die Rechner-Anforderung; die Software
bleibt GPU-unabhängig lauffähig.
