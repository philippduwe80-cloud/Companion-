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
