# Tower: Ubuntu 24.04 neben Windows 10 installieren (M1b.2)

Ziel: Der Tower bootet wahlweise Windows 10 Pro oder Ubuntu 24.04 LTS
(Dual-Boot auf derselben SSD). Ubuntu bekommt ca. 200 GB. Windows bleibt
unverändert nutzbar.

Tower (Stand 2026-12-15): Gigabyte Z97X-UD3H, i5-4570, 16 GB DDR3,
GTX 1660 Super 6 GB, SSD 1 TB Kingston NV2 (NVMe).

Benötigt: USB-Stick ≥ 8 GB (wird gelöscht), externe Platte o. Ä. für das
Backup, LAN-Kabel (einfacher als WLAN bei der Installation), ca. 1–2 Stunden.

> Jeder Schritt mit ⚠ verändert Partitionen oder Firmware-Einstellungen.
> Erst weitermachen, wenn der vorige Schritt geklappt hat.

## Befund am Tower (Ronny, 2026-12-16)

| Prüfung | Ergebnis | Folge |
|---|---|---|
| Partitionsstil SSD | **GPT** | Windows läuft im **UEFI-Modus** → Ubuntu ebenfalls per UEFI starten |
| Partitionen | 1 EFI 100 MB · 2 MSR 16 MB · 3 C: 930,9 GB · 4 Recovery 538 MB | EFI-Partition wird mitgenutzt; 100 MB reichen für GRUB (~15 MB) |
| BitLocker C: | vollständig entschlüsselt, Schutz aus | Schritt 1.3 entfällt |
| Secure Boot | aus (`Confirm-SecureBootUEFI` = False) | kein MOK-Schritt beim NVIDIA-Treiber |
| WinRE | aktiv auf Partition 4 | bleibt unberührt; der freie Bereich liegt zwischen C: und Recovery, das ist in Ordnung |

Offen bleiben damit: Backup (1.1), Schnellstart aus (1.4), C: verkleinern (1.5).

---

## Teil 1 – Vorbereitung in Windows

### 1.1 Backup ⚠
Wichtige Daten auf externe Platte kopieren. Optional zusätzlich ein
Systemabbild (Systemsteuerung → „Sichern und Wiederherstellen (Windows 7)“
→ „Systemabbild erstellen“). Ohne Backup nicht partitionieren.

### 1.2 BIOS-Modus von Windows prüfen
`Win+R` → `msinfo32` → Zeile **BIOS-Modus**:
- **UEFI** → so weitermachen (Normalfall).
- **Legacy** → Ubuntu muss dann ebenfalls im Legacy-Modus starten (im
  Bootmenü den Stick-Eintrag *ohne* „UEFI:“ wählen). Vor dem Weitermachen
  kurz melden, dann passe ich die Anleitung an.

Dort auch **Sicherer Startzustand** notieren (Ein/Aus/Nicht unterstützt),
wichtig für den NVIDIA-Treiber (Teil 4.2).

### 1.3 BitLocker prüfen
Eingabeaufforderung **als Administrator**:
```
manage-bde -status C:
```
- „Schutzstatus: Der Schutz ist deaktiviert“ bzw. „Vollständig
  entschlüsselt“ → nichts zu tun.
- Ist BitLocker aktiv: Wiederherstellungsschlüssel sichern
  (Systemsteuerung → BitLocker → „Wiederherstellungsschlüssel sichern“)
  und BitLocker für die Installation **anhalten**:
  `manage-bde -protectors -disable C: -RebootCount 3`.
  Hintergrund: Änderungen am Bootmenü lösen sonst die Abfrage des
  Wiederherstellungsschlüssels aus.

### 1.4 Schnellstart und Ruhezustand aus
Als Administrator:
```
powercfg /h off
```
Das schaltet Ruhezustand **und** Schnellstart ab. Grund: Mit Schnellstart
bleibt die Windows-Partition „halb gemountet“, Ubuntu könnte sie dann
beschädigen, und die Partitionsverkleinerung kann scheitern.

### 1.5 Platz für Ubuntu freigeben ⚠
1. `Win+R` → `diskmgmt.msc` (Datenträgerverwaltung).
2. Rechtsklick auf **C:** → **Volume verkleinern…**
3. Bei „Zu verkleinernder Speicherplatz in MB“ **204800** (= 200 GB) eintragen.
4. Danach steht hinter C: ein Block **„Nicht zugeordnet“ ~200 GB**.
   **Nicht** formatieren, nicht neue Partition anlegen, so lassen.

Bietet Windows weniger als 200 GB an (unverschiebbare Dateien): Kurz melden.
Abhilfe meist: Systemwiederherstellung vorübergehend aus, Auslagerungsdatei
vorübergehend aus, Neustart, erneut verkleinern.

Bei der Gelegenheit prüfen: Es gibt eine kleine Partition
**„EFI-Systempartition“** (meist 100–500 MB). Ubuntu nutzt sie mit.

### 1.6 Uhrzeit (nur zur Info)
Windows speichert die Hardware-Uhr als Ortszeit, Ubuntu als UTC. Ohne
Anpassung geht nach jedem Wechsel die Uhr um 1 h falsch. Wird in Teil 4.4
in Ubuntu gelöst.

### 1.7 Installations-Stick erstellen
1. ISO **24.04.x LTS** (neueste Punktversion) laden, je nach Weg in Teil 3:
   - **3A von Hand:** Ubuntu **Desktop** (<https://ubuntu.com/download/desktop>).
   - **3B autoinstall:** Ubuntu **Server** (<https://ubuntu.com/download/server>).
     Nur dort ist die Partitionierung von Hand trotz autoinstall belegt;
     beim Desktop-ISO droht sonst das Löschen der ganzen SSD.
   In beiden Fällen gibt es am Ende eine Oberfläche (bei 3B über das Paket
   `ubuntu-desktop-minimal`) für Kinect-Tests mit Bildvorschau; später reicht SSH.
2. Prüfsumme vergleichen (optional, empfohlen): PowerShell
   `Get-FileHash .\ubuntu-24.04*.iso` mit der SHA256-Angabe auf der
   Download-Seite vergleichen.
3. Stick mit **Rufus** (<https://rufus.ie>) schreiben:
   Partitionsschema **GPT**, Zielsystem **UEFI** (bei Legacy aus 1.2: MBR / BIOS).
   Oder balenaEtcher. Alternativ Ventoy.

---

## Teil 2 – BIOS/UEFI-Einstellungen (Gigabyte Z97X-UD3H) ⚠

Neustart, beim Start **Entf** drücken → BIOS. Einstellungen vorher abfotografieren.

| Einstellung | Wert | Wo (ungefähr) | Warum |
|---|---|---|---|
| **XHCI Mode** | **Enabled** | Peripherals → USB Configuration | USB 3 vom Intel-Controller, nötig für Kinect v2 (M1b.3) |
| **Fast Boot** | **Disabled** | BIOS Features | sonst wird der USB-Stick ggf. nicht erkannt |
| **Windows 8/10 Features** | unverändert lassen (meist „Windows 8/10“) | BIOS Features | |
| **CSM Support** | unverändert lassen | BIOS Features | muss zum BIOS-Modus aus 1.2 passen |
| **Secure Boot** | unverändert lassen | BIOS Features | siehe 4.2 |

Speichern mit **F10**. Die Menünamen können je BIOS-Version leicht abweichen.

---

## Teil 3 – Ubuntu installieren

Zwei Wege, das Ergebnis ist gleich:

- **3A – von Hand** mit dem Desktop-ISO (Abschnitte 3.1–3.3).
- **3B – autoinstall** mit dem Server-ISO und `scripts/tower/autoinstall.yaml`
  (Abschnitt 3B). Sprache, Benutzer, Treiber, SSH, Pakete, Uhrzeit und
  GRUB sind dort festgelegt; nur die Partitionierung machst du von Hand.

Danach in beiden Fällen Teil 4 bzw. `scripts/tower/setup.sh`.

### 3.1 Vom Stick starten
Stick einstecken (am besten hinten am Mainboard), Neustart, **F12** drücken
→ Bootmenü → Eintrag **„UEFI: <Stickname>“** wählen.
Im GRUB-Menü: „Try or Install Ubuntu“.

Bild schwarz/flackert (NVIDIA)? Neu starten, im GRUB-Menü auf dem Eintrag
**e** drücken, in der Zeile mit `linux` hinter `quiet splash` das Wort
`nomodeset` ergänzen, **F10**.

### 3.2 Installer
1. Sprache **Deutsch**, Tastatur **Deutsch**.
2. Netzwerk: LAN verbinden.
3. „Ubuntu installieren“ → „Interaktive Installation“ → „Standardauswahl“.
4. **Drittanbieter-Software für Grafik- und WLAN-Hardware installieren**:
   ✅ ankreuzen (installiert den NVIDIA-Treiber gleich mit).
   Häkchen bei zusätzlichen Medienformaten nach Belieben.
5. **Installationsart** ⚠ – das ist der kritische Schritt:
   - Wird **„Ubuntu neben Windows Boot Manager installieren“** angeboten:
     wählen. Der Installer nutzt den freien Bereich aus 1.5.
     Kontrollieren, dass als Ziel der freie Bereich (~200 GB) angezeigt wird
     und Windows **nicht** verkleinert oder gelöscht wird.
   - Sonst **„Manuelle Installation“**:
     - Den Eintrag **„Freier Speicherplatz“ ~200 GB** auswählen → **+**
     - Größe: alles, Format: **ext4**, Einhängepunkt: **/**
     - Die bestehende **EFI-Partition** (FAT32, 100–500 MB) **nicht formatieren**;
       als „Gerät für die Bootloader-Installation“ die ganze SSD
       (`/dev/nvme0n1`) lassen.
     - Windows-Partitionen (NTFS) **nicht anfassen**.
   - **Nie** „Festplatte löschen und Ubuntu installieren“ wählen.
   - Keine eigene Swap-Partition nötig, Ubuntu legt eine Swap-Datei an.
   - Verschlüsselung: nicht empfohlen für den Tower (Autostart ohne Tastatur
     ist Ziel). Falls doch gewünscht, vorher melden.
6. Benutzer anlegen:
   - Name frei, **Rechnername: `tower`** (passt zu `config/tower.toml`).
   - Passwort sicher wählen und merken.
   - „Passwort zum Anmelden abfragen“ lassen.
7. Zeitzone: Berlin.
8. Zusammenfassung prüfen (Ziel = freier Bereich!), dann **Installieren**.
9. Am Ende Neustart, Stick abziehen, wenn dazu aufgefordert.

### 3B – autoinstall (Server-ISO)

Warum Server-ISO: Dort ist `interactive-sections` (Partitionierung von Hand
trotz autoinstall) dokumentiert und erprobt; beim Desktop-Installer ist das
nicht sicher belegt. Eine schlanke Oberfläche kommt über das Paket
`ubuntu-desktop-minimal` trotzdem mit (Zeile in der Datei löschen für einen
reinen Server).

1. **Ubuntu Server 24.04.x LTS** laden (<https://ubuntu.com/download/server>)
   und wie in 1.7 mit Rufus auf den Stick schreiben (Modus „ISO-Abbild“,
   damit der Stick beschreibbar bleibt).
2. `scripts/tower/autoinstall.yaml` anpassen:
   - `username`, `realname`
   - `password`: Hash erzeugen, z. B. in Termux `pkg install openssl-tool`
     und `openssl passwd -6`, den ganzen Wert `$6$…` in Anführungszeichen
     eintragen. Kein Klartext-Passwort.
   - optional `authorized-keys` (öffentlicher SSH-Schlüssel)
   - optional WLAN: den auskommentierten `network:`-Block aktivieren.
     **Echte WLAN-Daten nur in die Kopie auf dem Stick**, das Repo ist
     öffentlich. LAN während der Installation bleibt die sichere Wahl.
   - automatische Anmeldung ist eingestellt (für Sunshine); der Name in
     `AutomaticLogin=` muss zu `username` passen.
3. Die Datei als **`autoinstall.yaml` ins Hauptverzeichnis des Sticks**
   kopieren.
4. Vom Stick starten (F12 → „UEFI: …“), „Try or Install Ubuntu Server“.
5. Der Installer fragt **„Continue with autoinstall? (yes|no)“** → `yes`.
6. Es erscheint nur der Schritt **Speicher** („Guided storage configuration“) ⚠:
   - **Achtung:** Vorausgewählt ist **„Use an entire disk“**, das löscht
     Windows. Mit den Pfeiltasten auf **„Custom storage layout“** gehen und
     mit Leertaste/Enter auswählen, erst dann „Done“.
   - **Am Tower erprobt (2026-12-18):** Der Installer zeigte den freien
     Bereich nicht an, im Menü der SSD fehlte „Add GPT Partition“. Lösung:
     In Windows (`diskmgmt.msc`) auf „Nicht zugeordnet“ ein **Neues einfaches
     Volume** anlegen, ohne Laufwerksbuchstaben (NTFS oder unformatiert).
     Im Installer diese Partition (an der Größe erkennen!) wählen →
     **Edit/Format** → ext4, Mount `/`. Dann SSD → „Use As Boot Device“.
     Die Partitionsnummern zählt der Installer nach Lage auf der Platte,
     sie können von Windows abweichen.
   - Im nächsten Bild unter „AVAILABLE DEVICES“ bei der SSD den Eintrag
     **„free space“ (~200 GB)** wählen → **„Add GPT Partition“** →
     Size leer lassen (= alles), Format **ext4**, Mount **/** → Create.
     Die vorhandenen Partitionen (EFI, MSR, NTFS, Recovery) **nicht**
     anwählen, nicht „Edit“, nicht „Reformat“.
   - Die SSD selbst (Zeile mit `nvme0n1` bzw. „KINGSTON“) wählen →
     **„Use As Boot Device“**. Die vorhandene EFI-Partition (100 MB) wird
     dadurch für `/boot/efi` genutzt, **ohne** sie zu formatieren.
     Fehlt der Menüpunkt, ist die SSD schon Boot-Gerät – dann weiter.
   - Kontrolle oben unter **„FILE SYSTEM SUMMARY“**, genau zwei Zeilen:
     - `/` – ca. 200 GB – **new ext4** – new partition
     - `/boot/efi` – 100 MB – **already formatted as vfat** – existing partition
       (steht dort „to be formatted as fat32“: abbrechen, nicht weiter)
   - „Done“ → es folgt **„Confirm destructive action“**. Dort darf nur die
     **neue** Partition als zu formatieren stehen. Steht dort eine
     bestehende Partition oder „disk … will be wiped“: **„No“** und melden.
     Sonst „Continue“.
   - Im Zweifel jederzeit **„Reset“** (setzt alle Änderungen im Speicher-
     Schritt zurück) oder Strom aus – bis „Continue“ ist nichts geschrieben.
7. Der Rest läuft allein (je nach Leitung 20–40 min, das Desktop-Paket
   lädt aus dem Netz). Am Ende startet der Tower neu, Stick abziehen.
8. Weiter mit 3.3, dann Teil 4. 4.2–4.4 sind durch autoinstall schon
   erledigt; 4.5/4.6 übernimmt `scripts/tower/setup.sh`:
   ```
   git clone https://github.com/philippduwe80-cloud/Companion-.git ~/Companion
   sh ~/Companion/scripts/tower/setup.sh
   ```

Optional Fernzugriff per **Sunshine/Moonlight** (nach der Anmeldung am
Desktop, nicht über SSH):
```
sh ~/Companion/scripts/tower/setup-sunshine.sh
```
Danach unter `https://localhost:47990` Zugang anlegen und Moonlight per PIN
koppeln. Kostet ohne verbundenen Client praktisch keine Leistung. Ohne
angeschlossenen Monitor ggf. HDMI-Dummy-Stecker nötig. Nur im Heimnetz
nutzen (Ports 47984–48010 nicht im Router freigeben).

Was bewusst **nicht** in autoinstall steckt: Repo, venv, Sunshine,
libfreenect2, Docker, ROS 2. Autoinstall läuft genau einmal und Fehler sind dort schwer
zu sehen; diese Teile kommen als wiederholbare Skripte im Repo, je in
ihrem Meilenstein-Schritt (libfreenect2 in M1b.3, ROS 2 in M6).

### 3C – Installation unvollständig (z. B. ohne Internet abgebrochen)

Startet das teilinstallierte System und klappt die Anmeldung, holt ein
Skript den Rest nach (LAN-Kabel einstecken):
```
git clone -b claude/project-thread-odelob https://github.com/philippduwe80-cloud/Companion-.git ~/Companion
sudo sh ~/Companion/scripts/tower/finish-install.sh
sudo reboot
```
(Nach dem Merge des PR: Branch-Angabe `-b …` weglassen.)
Windows fehlt bis dahin evtl. im GRUB-Menü → F12 → „Windows Boot Manager“.

### 3.3 Erster Neustart
Es erscheint das **GRUB-Menü** mit „Ubuntu“ und „Windows Boot Manager“.
Beide einmal starten und prüfen.

- Startet direkt Windows ohne Menü: BIOS → Boot → **Boot Option #1 = „ubuntu“**.
- Fehlt Windows im Menü: in Ubuntu
  ```
  echo 'GRUB_DISABLE_OS_PROBER=false' | sudo tee -a /etc/default/grub
  sudo update-grub
  ```
- BitLocker aus 1.3 angehalten? In Windows wieder aktivieren:
  `manage-bde -protectors -enable C:`.

---

## Teil 4 – Nach der Installation (Ubuntu)

Terminal öffnen (**Strg+Alt+T**).

### 4.1 System aktualisieren
```
sudo apt update && sudo apt full-upgrade -y
sudo reboot
```

### 4.2 NVIDIA-Treiber prüfen
```
nvidia-smi
```
Zeigt die Ausgabe „GeForce GTX 1660 SUPER“: fertig.
Sonst:
```
ubuntu-drivers list
sudo ubuntu-drivers install
sudo reboot
```
Ist **Secure Boot an**, fragt Ubuntu bei der Treiberinstallation nach einem
Kennwort und beim nächsten Neustart erscheint ein blauer Bildschirm
**„Perform MOK management“** → „Enroll MOK“ → „Continue“ → dasselbe
Kennwort → „Reboot“. Nicht überspringen, sonst lädt der Treiber nicht.

### 4.3 SSH einschalten (für Fernzugriff und Claude-Anleitungen)
```
sudo apt install -y openssh-server
sudo systemctl enable --now ssh
ip -4 addr show | grep inet
```
Die IP notieren (später fest im Router vergeben, z. B. als `tower`).

### 4.4 Uhrzeit mit Windows abstimmen
Variante A (in Ubuntu, einfach):
```
sudo timedatectl set-local-rtc 1 --adjust-system-clock
```
(Variante B wäre Windows auf UTC umzustellen; Variante A reicht.)

### 4.5 Grundpakete für Companion
```
sudo apt install -y git python3 python3-venv python3-pip build-essential cmake pkg-config usbutils
python3 --version        # erwartet 3.12.x
```
Repo klonen und Tests laufen lassen:
```
git clone https://github.com/philippduwe80-cloud/Companion-.git ~/Companion
cd ~/Companion
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q
ruff check . && ruff format --check .
```

### 4.6 USB-3-Controller für die Kinect (Vorbereitung M1b.3)
```
lspci | grep -i usb
lsusb -t
```
Erwartet: ein **Intel … xHCI** (Chipsatz) und ein **NVIDIA … USB 3.1 Host
Controller** (USB-C der Grafikkarte). Ausgaben bitte in den Thread kopieren,
damit wir die Port-Zuordnung (blaue Ports hinten) für die Kinect festhalten.

---

## Prüfliste (Abnahme M1b.2)

**Ergebnis am Tower (Ronny, 2026-12-18):** Ubuntu 24.04.5 (Kernel 6.8) auf
eigener Partition (~293 GB), Benutzer/Rechner `tower`. Weg: autoinstall
(Server-ISO) brach mangels Internet ab (WLAN-Stick, wpasupplicant fehlte) →
wpasupplicant vom Stick per dpkg, dann `finish-install.sh`. Geprüft:
Windows startet über GRUB; `nvidia-smi` zeigt GTX 1660 Super (Treiber
620.73.04, 6 GB); Desktop läuft; `setup.sh` (pytest + ruff) grün; WLAN
(TP-Link 2357:0138, Treiber rtw_8822bu) verbunden; Sunshine installiert.
Offen: BIOS „XHCI Mode“ bestätigen, SSH-Zugang von außen testen, Uhrzeit
nach Wechsel Windows ↔ Ubuntu prüfen.

- [ ] Windows startet weiterhin normal, Daten vorhanden
- [ ] Ubuntu startet über das GRUB-Menü
- [ ] `nvidia-smi` zeigt die GTX 1660 Super
- [ ] Uhrzeit stimmt nach Wechsel Windows ↔ Ubuntu
- [ ] SSH-Zugang vom Handy/PC aus funktioniert (`ssh <user>@<ip>`)
- [ ] `pytest` und `ruff` laufen im geklonten Repo grün
- [ ] Ausgabe von `lspci | grep -i usb` und `lsusb -t` liegt vor
- [ ] BIOS: XHCI Mode = Enabled

## Rückweg (falls nötig)

Ubuntu entfernen: In Windows die Ubuntu-Partition in `diskmgmt.msc` löschen
und C: erweitern, dann im BIOS „Windows Boot Manager“ als ersten Booteintrag
setzen. Den GRUB-Eintrag in der EFI-Partition entfernen
(`bcdedit /enum firmware` bzw. `mountvol S: /s` → `S:\EFI\ubuntu` löschen).
Vorher melden, dann gibt es eine genaue Anleitung.
