# Sicherheit und Datenschutz

Grundsätze aus CLAUDE.md §8 und ihr Stand in M0.

| Grundsatz | Stand M0 |
|---|---|
| Local First, keine Cloud | Erfüllt: keine externen Verbindungen, keine Fremdpakete zur Laufzeit |
| Rohvideo/-audio nicht dauerhaft speichern | Noch keine Sensorik; `data/`, `logs/`, `runtime/` sind vom Git ausgeschlossen |
| Daten löschbar | Laufzeitdaten liegen nur in `data/`, `logs/`, `runtime/` und können gelöscht werden |
| Keine Zugangsdaten im Code | Erfüllt; Konfiguration in `config/`, gerätespezifisch in `config/local.toml` (nicht im Git) |
| Aufnahme erkennbar, Kamera/Mikrofon abschaltbar | M1.7: Aufnahmeanzeige im Dashboard; Schalter per `companion privacy` und im Dashboard (mit Token), Zustand übersteht Neustarts, unlesbare Datei = alles aus (D15) |
| Fehlerhafte Eingaben lösen keine Aktionen aus | Protokoll prüft jede Nachricht, ungültige werden abgewiesen; es gibt noch keine Aktoren |
| Aktorsicherheit unabhängig vom LLM | Ab M6 |

## Bekannte Grenzen (offen)

- **Keine Authentifizierung und keine Verschlüsselung** im Gerätenetz. Jeder
  im selben Netz kann sich als Worker anmelden, eine bestehende Anmeldung mit
  gleicher `node_id` ersetzen oder Ereignisse einspeisen. Betrieb daher nur in
  einem vertrauenswürdigen Heimnetz. Vor Sensorik (M1) bzw. spätestens vor
  Aktoren (M6) nötig: gemeinsamer Schlüssel oder TLS mit Client-Zertifikaten.
- Der Server lauscht standardmäßig auf allen Schnittstellen (`0.0.0.0`);
  mit `[server] host` bzw. `COMPANION_SERVER_BIND` einschränkbar.
- Das Dashboard (M1.6) lauscht standardmäßig auf `0.0.0.0:8000` ohne
  Verschlüsselung. Ohne `[dashboard] token` kann jeder im WLAN Transkripte
  und Knotenstatus lesen; mit Token nur, wer es kennt (über HTTP im Klartext
  übertragen). Ohne Token kann es nichts schalten; mit Token kann jeder, der
  das Token kennt, Kamera und Mikrofon an- und ausschalten (M1.7, D15). Das
  Cookie ist `SameSite=Strict`, Schaltanfragen müssen JSON sein (Schutz
  gegen Anfragen fremder Seiten). Nur auf dem Gerät: `host = "127.0.0.1"`.
- **Kamera „aus“ ist nicht ganz aus:** Der Bild-Dienst endet, aber die App
  IP Webcam hält die Kamera und ihren Strom (Port 8080 auf nord2-02) weiter
  offen. Ganz aus nur durch Stoppen der App. Das Mikrofon wird dagegen auch
  in PulseAudio freigegeben (`module-sles-source` entladen).
- Wer Zugriff auf die Termux-Konsole von nord2-01 hat, kann per
  `companion privacy` schalten; der Worker schaltet nur auf Anweisung des
  Servers (Gerätenetz ohne Authentifizierung, siehe oben).
  Transkripte liegen nur im Speicher und sind nach einem Neustart weg.
- Logs können Gerätenamen und IP-Adressen enthalten; sie rotieren
  (5 × 1 MB je Knoten) und bleiben lokal.
