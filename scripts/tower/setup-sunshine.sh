#!/bin/sh
# Optional: Sunshine (Fernzugriff auf den Desktop, Client: Moonlight) auf dem
# Tower einrichten. Nach der Installation als normaler Benutzer ausführen,
# in einer grafischen Sitzung (automatische Anmeldung, siehe autoinstall.yaml):
#   sh scripts/tower/setup-sunshine.sh [URL-zum-.deb]
#
# Was das Skript ändert (fragt per sudo nach dem Passwort):
#   1. ermittelt über die GitHub-API das Sunshine-Paket für Ubuntu 24.04
#      (neueste Version), lädt es in ein temporäres Verzeichnis und
#      installiert es per apt
#   2. erlaubt Sunshine die Bildschirmaufnahme (setcap cap_sys_admin+p)
#   3. nimmt den Benutzer in die Gruppe "input" auf (Maus/Tastatur über Moonlight)
#   4. aktiviert den Benutzerdienst "sunshine" (Autostart mit der Sitzung)
# Zugangsdaten für die Weboberfläche und das Koppeln mit Moonlight (PIN)
# erfolgen danach von Hand unter https://localhost:47990.
set -eu
URL="${1:-}"
API="https://api.github.com/repos/LizardByte/Sunshine/releases/latest"

if [ "$(id -u)" = "0" ]; then
    echo "Bitte als normaler Benutzer ausführen, nicht als root." >&2
    exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "1/4 Sunshine laden und installieren …"
if [ -z "$URL" ]; then
    # Dateinamen der neuesten Version über die GitHub-API ermitteln
    # Namen: früher sunshine-ubuntu-24.04-amd64.deb, seit 2026
    # sunshine_<version>-1+ubuntu24.04_amd64.deb; -L folgt einem Repo-Umzug.
    URL="$(curl -fsSL "$API" | grep -o '"browser_download_url": *"[^"]*ubuntu-\{0,1\}24\.04[^"]*amd64[^"]*\.deb"' \
        | head -n 1 | sed 's/.*"\(https[^"]*\)"$/\1/')" || true
fi
if [ -z "$URL" ]; then
    echo "Keine .deb-Datei für Ubuntu 24.04 gefunden. Auf der Sunshine-Releaseseite" >&2
    echo "die passende Datei suchen und ihre URL als Argument übergeben." >&2
    exit 1
fi
echo "   $URL"
if ! curl -fL --retry 3 -o "$TMP/sunshine.deb" "$URL"; then
    echo "Download fehlgeschlagen. Aktuelle Datei für Ubuntu 24.04 auf der" >&2
    echo "Sunshine-Releaseseite suchen und die URL als Argument übergeben." >&2
    exit 1
fi
sudo apt-get install -y "$TMP/sunshine.deb"

echo "2/4 Bildschirmaufnahme erlauben …"
BIN="$(readlink -f "$(command -v sunshine)")"
sudo setcap cap_sys_admin+p "$BIN"

echo "3/4 Gruppe input …"
sudo usermod -aG input "$USER"

echo "4/4 Autostart …"
systemctl --user daemon-reload
# Der Name des Benutzerdienstes hängt von der Paketversion ab
# (z. B. sunshine.service oder app-dev.lizardbyte.app.Sunshine.service).
UNIT="$(systemctl --user list-unit-files --no-legend 2>/dev/null | awk '{print $1}' | grep -i sunshine | grep -v -i kms | head -n 1)" || true
if [ -n "$UNIT" ]; then
    echo "   Dienst: $UNIT"
    systemctl --user enable --now "$UNIT"
else
    echo "   Kein Benutzerdienst für Sunshine gefunden; von Hand starten: sunshine"
fi

echo "Fertig. Weboberfläche: https://localhost:47990 (Zugang anlegen, dann Moonlight koppeln)."
echo "Gruppe input wirkt nach Ab- und Anmelden."
