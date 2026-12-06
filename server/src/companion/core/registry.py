from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now():
    return datetime.now(timezone.utc).isoformat()


@dataclass
class WorkerRecord:
    node_id: str
    device_model: str
    architecture: str
    capabilities: list[dict[str, Any]]
    connection: Any = None
    status: str = "disconnected"
    registered_at: str = field(default_factory=utc_now)
    last_seen: str = field(default_factory=utc_now)
    resources: dict[str, Any] = field(default_factory=dict)


class WorkerRegistry:
    def __init__(self):
        self.workers: dict[str, WorkerRecord] = {}

    def register(self, payload: dict, connection):
        node_id = payload.get("node_id")
        device_model = payload.get("device_model")
        architecture = payload.get("architecture")
        capabilities = payload.get("capabilities", [])

        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError("Ungültige node_id.")

        if not isinstance(device_model, str) or not device_model.strip():
            raise ValueError("Ungültiges device_model.")

        if not isinstance(architecture, str):
            raise ValueError("Ungültige architecture.")

        if not isinstance(capabilities, list):
            raise ValueError("capabilities muss eine Liste sein.")

        if node_id in self.workers:
            existing = self.workers[node_id]

            if existing.connection is not None:
                raise ValueError(
                    f"Worker {node_id} ist bereits verbunden."
                )

        record = WorkerRecord(
            node_id=node_id,
            device_model=device_model,
            architecture=architecture,
            capabilities=capabilities,
            connection=connection,
            status="online",
        )

        self.workers[node_id] = record

        print(
            f"[REGISTRY] Worker registriert: "
            f"{node_id} ({device_model})"
        )

        return record

    def heartbeat(self, node_id: str, resources: dict):
        record = self.workers.get(node_id)

        if record is None:
            raise ValueError(f"Unbekannter Worker: {node_id}")

        if not isinstance(resources, dict):
            raise ValueError("resources muss ein Objekt sein.")

        record.last_seen = utc_now()
        record.resources = resources
        record.status = "online"

    def disconnect(self, node_id: str, connection):
        record = self.workers.get(node_id)

        if record is None:
            return

        # Eine alte Verbindung darf keine neuere Verbindung abmelden.
        if record.connection is not connection:
            return

        record.connection = None
        record.status = "disconnected"

        print(f"[REGISTRY] Worker getrennt: {node_id}")

    async def send_to(self, node_id: str, message: dict):
        record = self.workers.get(node_id)

        if record is None or record.connection is None:
            raise ConnectionError(f"Worker nicht verbunden: {node_id}")

        await record.connection.send(message)

    def snapshot(self):
        result = {}

        for node_id, record in self.workers.items():
            result[node_id] = {
                "device_model": record.device_model,
                "architecture": record.architecture,
                "capabilities": record.capabilities,
                "status": record.status,
                "registered_at": record.registered_at,
                "last_seen": record.last_seen,
                "resources": record.resources,
            }

        return result

    def print_status(self):
        print("\n[REGISTRY] WORKER-ÜBERSICHT")
        print("==========================")

        if not self.workers:
            print("Keine Worker registriert.")

        for node_id, record in self.workers.items():
            print(f"{node_id}: {record.status}")
            print(f"  Gerät: {record.device_model}")
            print(f"  Architektur: {record.architecture}")
            print(f"  Fähigkeiten: {record.capabilities}")
            print(f"  Ressourcen: {record.resources}")
            print(f"  Letzter Kontakt: {record.last_seen}")

        print("==========================\n")
