"""Verzeichnis der bekannten Worker-Knoten und ihres Verbindungszustands."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from .events import utc_now

log = logging.getLogger(__name__)


class Connection(Protocol):
    async def send(self, message: Any) -> None: ...

    async def close(self) -> None: ...


@dataclass
class WorkerRecord:
    node_id: str
    device_model: str
    architecture: str
    capabilities: list[dict[str, Any]]
    connection: Connection | None = None
    status: str = "disconnected"
    registered_at: str = field(default_factory=utc_now)
    last_seen: str = field(default_factory=utc_now)
    resources: dict[str, Any] = field(default_factory=dict)
    connect_count: int = 0

    def has_capability(self, name: str) -> bool:
        return any(
            cap.get("name") == name and cap.get("loaded", True)
            for cap in self.capabilities
        )


def _validate_capabilities(capabilities: Any) -> list[dict[str, Any]]:
    if not isinstance(capabilities, list):
        raise ValueError("capabilities muss eine Liste sein.")

    result = []
    for cap in capabilities:
        if not isinstance(cap, dict) or not isinstance(cap.get("name"), str):
            raise ValueError("Jede capability braucht ein Feld 'name'.")
        result.append(cap)
    return result


class WorkerRegistry:
    def __init__(self):
        self.workers: dict[str, WorkerRecord] = {}

    def register(
        self, payload: dict, connection: Connection
    ) -> tuple[WorkerRecord, Connection | None]:
        """Registriert einen Worker.

        Ist bereits eine Verbindung mit derselben ``node_id`` eingetragen, wird
        sie durch die neue ersetzt (z. B. nach WLAN-Abbruch, bei dem die alte
        Verbindung serverseitig noch nicht als getrennt erkannt wurde). Die
        ersetzte Verbindung wird zurückgegeben, damit der Aufrufer sie schließt.
        """
        node_id = payload.get("node_id")
        device_model = payload.get("device_model")
        architecture = payload.get("architecture")

        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError("Ungültige node_id.")

        if not isinstance(device_model, str) or not device_model.strip():
            raise ValueError("Ungültiges device_model.")

        if not isinstance(architecture, str):
            raise ValueError("Ungültige architecture.")

        capabilities = _validate_capabilities(payload.get("capabilities", []))

        previous = self.workers.get(node_id)
        replaced = None
        connect_count = 1

        if previous is not None:
            connect_count = previous.connect_count + 1
            old = previous.connection
            if old is not None and old is not connection:
                replaced = old
                log.warning(
                    "Worker %s meldet sich neu an, alte Verbindung wird ersetzt.",
                    node_id,
                )

        record = WorkerRecord(
            node_id=node_id,
            device_model=device_model,
            architecture=architecture,
            capabilities=capabilities,
            connection=connection,
            status="online",
            connect_count=connect_count,
        )
        if previous is not None:
            record.resources = previous.resources

        self.workers[node_id] = record
        log.info("Worker registriert: %s (%s)", node_id, device_model)

        return record, replaced

    def heartbeat(self, node_id: str, resources: dict) -> None:
        record = self.workers.get(node_id)

        if record is None:
            raise ValueError(f"Unbekannter Worker: {node_id}")

        if not isinstance(resources, dict):
            raise ValueError("resources muss ein Objekt sein.")

        record.last_seen = utc_now()
        record.resources = resources
        record.status = "online"

    def touch(self, node_id: str) -> None:
        record = self.workers.get(node_id)
        if record is not None:
            record.last_seen = utc_now()

    def disconnect(self, node_id: str, connection: Connection) -> bool:
        """Trägt eine Verbindung als getrennt ein.

        Gibt ``False`` zurück, wenn die Verbindung bereits ersetzt wurde; eine
        alte Verbindung darf keine neuere abmelden.
        """
        record = self.workers.get(node_id)

        if record is None or record.connection is not connection:
            return False

        record.connection = None
        record.status = "disconnected"
        log.info("Worker getrennt: %s", node_id)
        return True

    def online_workers(self) -> list[WorkerRecord]:
        return [
            record for record in self.workers.values() if record.connection is not None
        ]

    def find_worker(self, capability: str) -> WorkerRecord | None:
        """Wählt einen verbundenen Worker mit der Fähigkeit.

        Bei mehreren Kandidaten gewinnt der zuletzt aktive.
        """
        candidates = [
            record
            for record in self.online_workers()
            if record.has_capability(capability)
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda record: record.last_seen)

    async def send_to(self, node_id: str, message: Any) -> None:
        record = self.workers.get(node_id)

        if record is None or record.connection is None:
            raise ConnectionError(f"Worker nicht verbunden: {node_id}")

        await record.connection.send(message)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {
            node_id: {
                "device_model": record.device_model,
                "architecture": record.architecture,
                "capabilities": record.capabilities,
                "status": record.status,
                "registered_at": record.registered_at,
                "last_seen": record.last_seen,
                "resources": record.resources,
                "connect_count": record.connect_count,
            }
            for node_id, record in self.workers.items()
        }
