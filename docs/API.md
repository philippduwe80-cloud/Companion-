# Schnittstellen

## 1. Netzwerkprotokoll Core ↔ Worker (Schema-Version 1)

- Transport: TCP, Standardport 8765, eine Nachricht pro Zeile (UTF-8-JSON,
  Ende `\n`), max. 1 MiB pro Zeile.
- Jede Nachricht hat diese Hülle:

```json
{
  "type": "heartbeat",
  "schema_version": 1,
  "message_id": "6f1c…",
  "timestamp": "2026-12-07T12:00:00.000000+00:00",
  "source": "nord2-02",
  "payload": {}
}
```

| Feld | Pflicht | Bedeutung |
|---|---|---|
| `type` | ja | Nachrichtentyp (Tabelle unten) |
| `schema_version` | ja | muss `1` sein, sonst `error` |
| `message_id` | ja | eindeutige ID (UUID) |
| `timestamp` | ja | Sendezeit, ISO 8601 UTC |
| `source` | ja | Absender-Knoten; nach Registrierung muss er der `node_id` entsprechen |
| `payload` | ja | Objekt, Inhalt je Typ |

### Worker → Core

| type | payload | Antwort |
|---|---|---|
| `register` | `node_id`, `device_model`, `architecture`, `capabilities: [{name, installed, loaded}]` | `registered` oder `error` |
| `heartbeat` | `resources: {ram_available_mb, …}` | `heartbeat_ack` |
| `task_status` | `task_id`, `status: accepted\|running` | – (bei Fehler `error`) |
| `task_result` | `task_id`, `status: completed\|failed`, `result: {}` | – |
| `event` | `name`, `data: {}`, optional `confidence` (0–1) | – |

### Core → Worker

| type | payload |
|---|---|
| `registered` | `node_id`, `accepted: true`, `heartbeat_timeout` |
| `heartbeat_ack` | `ack`: `message_id` des Heartbeats |
| `task_assign` | `task_id`, `task_type`, `parameters: {}` |
| `error` | `message` |

### Ablauf

1. Worker verbindet sich (Timeout `connect_timeout`), sendet sofort `register`.
2. Core antwortet `registered`. Existiert bereits eine Verbindung mit derselben
   `node_id`, wird sie geschlossen und ersetzt.
3. Worker sendet alle `heartbeat_interval` Sekunden `heartbeat`, Core antwortet
   jeweils `heartbeat_ack`.
4. Kommt beim Core `heartbeat_timeout` Sekunden nichts an, trennt er. Kommt
   beim Worker 3 × `heartbeat_interval` nichts an, baut er neu auf.
5. Aufgaben: `task_assign` → `task_status accepted` → `task_status running` →
   `task_result`. Bricht die Verbindung vorher ab, setzt der Core die Aufgabe
   auf `failed` (`worker_disconnected`).

Eingebauter Aufgabentyp: `test` (Echo der Parameter). Weitere Typen über
`WorkerAgent.register_handler(task_type, async_handler)`.

### Kompatibilität

Inkompatible Änderungen erhöhen `schema_version`. Nachrichten mit anderer
Version werden mit `error` beantwortet.

## 2. Event-Bus (intern)

`Event`-Felder: `source`, `name`, `payload`, `confidence` (optional, 0–1),
`event_id`, `created_at` (UTC), `schema_version`.

| Ereignis | Quelle | payload |
|---|---|---|
| `system.startup` | core | `node_id` |
| `system.heartbeat` | heartbeat | `status` |
| `module.failed` | core | `module`, `error` |
| `worker.connected` | Server-Knoten | `node_id`, `device_model`, `reconnect` |
| `worker.disconnected` | Server-Knoten | `node_id`, `reason` |
| `task.<status>` | Worker-ID | `task_id` |
| beliebig (Worker-`event`) | Worker-ID | `data` |

Abonnieren mit `bus.subscribe(name)` oder `bus.subscribe("*")`. Volle Queues
verwerfen das älteste Ereignis.

## 3. Kommandozeile

```
companion [--config PFAD] status            Knoten- und Ordnerstatus
companion [--config PFAD] server [--console]
companion [--config PFAD] worker
companion [--config PFAD] run [--console]   Rolle aus [node] role
```

Exit-Codes: 0 ok, 1 Laufzeitfehler bzw. fehlende Ordner bei `status`,
2 Konfigurationsfehler.

## 4. Geplant

FastAPI (Verwaltung/Dashboard) und ROS-2-Topics folgen ab M1, siehe
docs/ROADMAP.md.
