"""TCP-Server des Core, an dem sich Worker-Knoten anmelden.

Aufgaben:
- Registrierung, Heartbeats und Aufgabenmeldungen der Worker entgegennehmen
- Verbindungen ohne Lebenszeichen nach ``heartbeat_timeout`` trennen
- Ereignisse der Worker auf den Event-Bus weiterreichen
- Uhrzeitversatz der Worker prüfen (``companion.core.clock``, M1b.1)
"""

from __future__ import annotations

import asyncio
import logging

from companion.core.bus import EventBus
from companion.core.clock import ClockError, ClockMonitor
from companion.core.events import Event, utc_now
from companion.core.registry import WorkerRegistry
from companion.core.sensor_schema import (
    SchemaError,
    is_sensor_event,
    parse_sensor_event,
)
from companion.core.tasks import TaskManager

from .protocol import (
    MAX_LINE_BYTES,
    WORKER_TO_CORE,
    Message,
    MessageType,
    ProtocolError,
    require_dict,
    require_str,
)
from .transport import LineConnection, enable_keepalive

log = logging.getLogger(__name__)


class WorkerServer:
    def __init__(
        self,
        registry: WorkerRegistry,
        task_manager: TaskManager | None = None,
        bus: EventBus | None = None,
        host: str = "0.0.0.0",
        port: int = 8765,
        heartbeat_timeout: float = 15.0,
        source: str = "core",
        clock: ClockMonitor | None = None,
    ):
        self.registry = registry
        self.clock = clock
        self.task_manager = task_manager
        self.bus = bus
        self.host = host
        self.port = port
        self.heartbeat_timeout = heartbeat_timeout
        self.source = source
        self.server: asyncio.Server | None = None
        self.connections: set[LineConnection] = set()

    @property
    def bound_port(self) -> int:
        """Tatsächlicher Port (nützlich bei ``port=0`` in Tests)."""
        if not self.server or not self.server.sockets:
            raise RuntimeError("Server läuft nicht.")
        return self.server.sockets[0].getsockname()[1]

    async def start(self) -> None:
        self.server = await asyncio.start_server(
            self.handle_client,
            self.host,
            self.port,
            limit=MAX_LINE_BYTES,
        )
        addresses = ", ".join(str(sock.getsockname()) for sock in self.server.sockets)
        log.info("Worker-Server aktiv: %s", addresses)

    async def stop(self) -> None:
        if self.server:
            self.server.close()

        for connection in list(self.connections):
            await connection.close()

        if self.server:
            await self.server.wait_closed()

        log.info("Worker-Server beendet.")

    async def _publish(
        self, name: str, source: str, payload: dict, confidence: float | None = None
    ) -> None:
        if self.bus is not None:
            await self.bus.publish(
                Event(source=source, name=name, payload=payload, confidence=confidence)
            )

    def _reply(self, message_type: str, payload: dict) -> Message:
        return Message(type=message_type, source=self.source, payload=payload)

    async def handle_client(self, reader, writer) -> None:
        enable_keepalive(writer)
        connection = LineConnection(reader, writer, WORKER_TO_CORE)
        self.connections.add(connection)
        log.info("Neue Verbindung: %s", connection.peer)
        reason = "Gegenseite hat geschlossen"

        try:
            while True:
                try:
                    message = await connection.receive(self.heartbeat_timeout)
                except TimeoutError:
                    reason = f"kein Lebenszeichen seit {self.heartbeat_timeout} s"
                    break
                except ProtocolError as error:
                    await self._send_error(connection, str(error))
                    continue

                if message is None:
                    break

                try:
                    await self._dispatch(connection, message)
                except (ProtocolError, ValueError, TypeError) as error:
                    await self._send_error(connection, str(error))
                except ConnectionError:
                    raise
                except Exception:
                    # Ein Programmfehler darf weder die Verbindung noch den
                    # Server beenden.
                    log.exception("Fehler bei Nachricht %s", message.type)
                    await self._send_error(connection, "Interner Fehler.")

        except ConnectionError as error:
            reason = str(error) or "Verbindungsfehler"

        finally:
            await self._cleanup(connection, reason)

    async def _send_error(self, connection: LineConnection, text: str) -> None:
        log.warning(
            "Ungültige Nachricht von %s: %s",
            connection.node_id or connection.peer,
            text,
        )
        try:
            await connection.send(self._reply(MessageType.ERROR, {"message": text}))
        except ConnectionError:
            pass

    async def _cleanup(self, connection: LineConnection, reason: str) -> None:
        self.connections.discard(connection)
        node_id = connection.node_id

        if node_id and self.registry.disconnect(node_id, connection):
            if self.clock is not None:
                self.clock.forget(node_id)
            if self.task_manager is not None:
                self.task_manager.worker_disconnected(node_id)
            await self._publish(
                "worker.disconnected",
                self.source,
                {"node_id": node_id, "reason": reason},
            )

        await connection.close()
        log.info("Verbindung beendet: %s (%s)", node_id or connection.peer, reason)

    async def _dispatch(self, connection: LineConnection, message: Message):
        payload = message.payload
        received_at = utc_now()

        if message.type == MessageType.REGISTER:
            await self._handle_register(connection, payload)
            return

        node_id = connection.node_id
        if node_id is None:
            raise ProtocolError(f"'{message.type}' vor Registrierung.")

        if message.source != node_id:
            raise ProtocolError(
                f"source '{message.source}' passt nicht zu '{node_id}'."
            )

        self.registry.touch(node_id)

        if message.type == MessageType.HEARTBEAT:
            resources = require_dict(payload, "resources", {})
            self.registry.heartbeat(node_id, resources)
            await connection.send(
                self._reply(
                    MessageType.HEARTBEAT_ACK,
                    {"ack": message.message_id, "received_at": received_at},
                )
            )
            report = payload.get("clock")
            if report is not None:
                await self._check_clock(node_id, report)

        elif message.type in (MessageType.TASK_STATUS, MessageType.TASK_RESULT):
            if self.task_manager is None:
                raise ProtocolError("Keine Aufgabenverwaltung vorhanden.")
            if message.type == MessageType.TASK_STATUS:
                task = self.task_manager.handle_status(node_id, payload)
            else:
                task = self.task_manager.handle_result(node_id, payload)
            await self._publish(
                f"task.{task.status}", node_id, {"task_id": task.task_id}
            )

        elif message.type == MessageType.EVENT:
            name = require_str(payload, "name")
            data = require_dict(payload, "data", {})
            confidence = payload.get("confidence")
            if confidence is not None and not isinstance(confidence, int | float):
                raise ProtocolError("confidence muss eine Zahl sein.")
            if is_sensor_event(name):
                try:
                    parse_sensor_event(name, data)
                except SchemaError as error:
                    raise ProtocolError(f"{name}: {error}") from error
            await self._publish(name, node_id, data, confidence)

    async def _check_clock(self, node_id: str, report) -> None:
        """Versatzmeldung eines Workers prüfen; bei Zustandswechsel melden."""
        if self.clock is None:
            return
        if not isinstance(report, dict):
            raise ProtocolError("clock muss ein Objekt sein.")
        try:
            changed = self.clock.update(node_id, report)
        except ClockError as error:
            raise ProtocolError(str(error)) from error
        if changed:
            state = self.clock.states[node_id]
            await self._publish(
                "clock.offset",
                self.source,
                {
                    "node_id": node_id,
                    **state,
                    "max_offset_s": self.clock.max_offset_s,
                },
            )

    async def _handle_register(self, connection: LineConnection, payload):
        if connection.node_id is not None:
            raise ProtocolError("Worker ist bereits registriert.")

        record, replaced = self.registry.register(payload, connection)
        connection.node_id = record.node_id

        if replaced is not None:
            log.warning(
                "Neue Anmeldung als %s (%s) ersetzt bestehende Verbindung (%s). "
                "Wiederholt sich das, laufen zwei Worker mit derselben ID.",
                record.node_id,
                connection.peer,
                getattr(replaced, "peer", "?"),
            )
            if self.task_manager is not None:
                self.task_manager.worker_disconnected(record.node_id)
            await replaced.close()

        await connection.send(
            self._reply(
                MessageType.REGISTERED,
                {
                    "node_id": record.node_id,
                    "accepted": True,
                    "heartbeat_timeout": self.heartbeat_timeout,
                },
            )
        )
        await self._publish(
            "worker.connected",
            self.source,
            {
                "node_id": record.node_id,
                "device_model": record.device_model,
                "reconnect": record.connect_count > 1,
            },
        )
