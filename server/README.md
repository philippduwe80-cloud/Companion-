# Companion

Modularer persönlicher KI-Assistent mit mehreren vernetzten Geräten.

## Grundmodule

- core: Koordination, Dialog und Entscheidungslogik
- perception: Kamera, Position, Personen und Objekte
- voice: Spracheingabe und Sprachausgabe
- memory: Langzeitgedächtnis, Ereignisse und räumliches Wissen
- actions: Aktionsplanung und Aktuatorsteuerung
- device: Kommunikation zwischen Geräten

## Architekturprinzipien

- Module sind voneinander unabhängig.
- Der Core koordiniert die Module.
- Geräte haben feste logische IDs.
- Netzwerkadressen sind konfigurierbar und nicht fest in den Code eingebaut.
- Daten und Programmcode bleiben getrennt.
- Dienste sollen einzeln startbar und überwachbar sein.
