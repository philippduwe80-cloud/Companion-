"""Worker-Agent: verbindet einen Knoten mit dem Core und führt Aufgaben aus.

Verbindungsverhalten (siehe docs/API.md, Abschnitt Verbindung):
- Bei Verbindungsverlust wird automatisch neu verbunden, mit exponentiellem
  Backoff plus Zufallsanteil zwischen ``reconnect_min_delay`` und
  ``reconnect_max_delay``. Nach erfolgreicher Registrierung beginnt der
  Backoff wieder beim Minimum.
- Kommt länger als 3 Heartbeat-Intervalle keine Nachricht vom Core (jeder
  Heartbeat wird mit ``heartbeat_ack`` beantwortet), gilt die Verbindung als
  tot und wird neu aufgebaut. So werden auch halb offene Verbindungen nach
  WLAN-Abbruch erkannt.
- Aus Heartbeat und ``heartbeat_ack`` misst der Worker seinen Uhrzeitversatz
  zum Core und meldet ihn im nächsten Heartbeat (``companion.core.clock``).
- Nach jeder Registrierung laufen die Rückrufe in ``on_connect`` (z. B.
  ``camera.info`` senden, M1b.1).
"""

from __future__ import annotations

import asyncio
import logging
import platform
import random
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from companion.core.clock import (
    ClockError,
    ClockEstimator,
    clock_sample,
    parse_time,
)
from companion.core.events import utc_now

from .protocol import (
    CORE_TO_WORKER,
    MAX_LINE_BYTES,
    Message,
    MessageType,
    ProtocolError,
)
from .transport import LineConnection, enable_keepalive

log = logging.getLogger(__name__)

TaskHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
ConnectHook = Callable[[], Awaitable[None]]
# Höchstzahl offener Heartbeats, deren Sendezeit gemerkt wird.
MAX_PENDING_HEARTBEATS = 16


def available_ram_mb() -> int | None:
    meminfo = Path("/proc/meminfo")
    try:
        for line in meminfo.read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return round(int(line.split()[1]) / 1024)
    except (OSError, ValueError, IndexError):
        return None
    return None


class RegistrationError(ConnectionError):
    """Core hat die Registrierung abgelehnt oder nicht beantwortet."""


class WorkerAgent:
    def __init__(
        self,
        node_id: str,
        device_model: str,
        host: str,
        port: int,
        capabilities: tuple[str, ...] | list[str] = ("worker_agent",),
        heartbeat_interval: float = 5.0,
        connect_timeout: float = 10.0,
        reconnect_min_delay: float = 1.0,
        reconnect_max_delay: float = 30.0,
    ):
        self.node_id = node_id
        self.device_model = device_model
        self.host = host
        self.port = port
        self.capabilities = list(capabilities)
        self.heartbeat_interval = heartbeat_interval
        self.connect_timeout = connect_timeout
        self.reconnect_min_delay = reconnect_min_delay
        self.reconnect_max_delay = reconnect_max_delay

        self.stop_event = asyncio.Event()
        self.connected = asyncio.Event()
        self.connection: LineConnection | None = None
        self.session_count = 0
        self.handlers: dict[str, TaskHandler] = {"test": self._task_test}
        self._task_jobs: set[asyncio.Task] = set()
        self.clock = ClockEstimator()
        self._pending_heartbeats: dict[str, str] = {}
        self.on_connect: list[ConnectHook] = []

    # -- Aufgaben -----------------------------------------------------------

    def register_handler(self, task_type: str, handler: TaskHandler) -> None:
        self.handlers[task_type] = handler

    async def _task_test(self, parameters: dict[str, Any]) -> dict[str, Any]:
        return {
            "message": "Aufgabe erfolgreich ausgeführt.",
            "worker_id": self.node_id,
            "received_parameters": parameters,
            "executed_at": utc_now(),
        }

    async def _execute_task(self, connection: LineConnection, payload: dict):
        task_id = payload.get("task_id")
        task_type = payload.get("task_type")
        parameters = payload.get("parameters", {})

        if not isinstance(task_id, str) or not isinstance(parameters, dict):
            log.warning("Ungültige Aufgabe verworfen: %s", payload)
            return

        log.info("Aufgabe erhalten: %s (%s)", task_id, task_type)

        try:
            await self._send(
                connection,
                MessageType.TASK_STATUS,
                {"task_id": task_id, "status": "accepted"},
            )
            handler = self.handlers.get(task_type)

            if handler is None:
                status = "failed"
                result = {"error": f"Unbekannter Aufgabentyp: {task_type}"}
            else:
                await self._send(
                    connection,
                    MessageType.TASK_STATUS,
                    {"task_id": task_id, "status": "running"},
                )
                try:
                    result = await handler(parameters)
                    status = "completed"
                except Exception as error:
                    log.exception("Aufgabe %s fehlgeschlagen", task_id)
                    status = "failed"
                    result = {"error": repr(error)}

            await self._send(
                connection,
                MessageType.TASK_RESULT,
                {"task_id": task_id, "status": status, "result": result},
            )
            log.info("Ergebnis übermittelt: %s (%s)", task_id, status)
        except ConnectionError as error:
            log.warning("Ergebnis für %s nicht übermittelt: %s", task_id, error)

    # -- Verbindung ---------------------------------------------------------

    async def _send(self, connection, message_type: str, payload: dict):
        await connection.send(
            Message(type=message_type, source=self.node_id, payload=payload)
        )

    def registration_payload(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "device_model": self.device_model,
            "architecture": platform.machine(),
            "capabilities": [
                {"name": name, "installed": True, "loaded": True}
                for name in self.capabilities
            ],
        }

    async def send_event(
        self, name: str, data: dict[str, Any], confidence: float | None = None
    ) -> None:
        """Sendet ein Ereignis an den Core (nur bei bestehender Verbindung)."""
        if self.connection is None or not self.connected.is_set():
            raise ConnectionError("Nicht mit dem Core verbunden.")
        payload: dict[str, Any] = {"name": name, "data": data}
        if confidence is not None:
            payload["confidence"] = confidence
        await self._send(self.connection, MessageType.EVENT, payload)

    async def _connect(self) -> LineConnection:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port, limit=MAX_LINE_BYTES),
            self.connect_timeout,
        )
        enable_keepalive(writer)
        connection = LineConnection(reader, writer, CORE_TO_WORKER)

        try:
            await self._send(
                connection, MessageType.REGISTER, self.registration_payload()
            )
            response = await connection.receive(self.connect_timeout)
        except (TimeoutError, ProtocolError) as error:
            await connection.close()
            raise RegistrationError(
                f"Keine gültige Registrierungsantwort: {error!r}"
            ) from error
        except BaseException:
            await connection.close()
            raise

        if (
            response is None
            or response.type != MessageType.REGISTERED
            or not response.payload.get("accepted")
        ):
            await connection.close()
            detail = response.payload if response else "Verbindung geschlossen"
            raise RegistrationError(f"Registrierung abgelehnt: {detail}")

        return connection

    async def _heartbeat_loop(self, connection: LineConnection):
        while True:
            payload: dict[str, Any] = {
                "resources": {"ram_available_mb": available_ram_mb()}
            }
            report = self.clock.report()
            if report is not None:
                payload["clock"] = report
            message = Message(
                type=MessageType.HEARTBEAT, source=self.node_id, payload=payload
            )
            if len(self._pending_heartbeats) >= MAX_PENDING_HEARTBEATS:
                self._pending_heartbeats.clear()
            self._pending_heartbeats[message.message_id] = message.timestamp
            await connection.send(message)
            await asyncio.sleep(self.heartbeat_interval)

    def _handle_heartbeat_ack(self, message: Message) -> None:
        """Uhrzeitversatz aus Heartbeat und Antwort messen (Moduldoku clock)."""
        received = utc_now()
        sent = self._pending_heartbeats.pop(str(message.payload.get("ack")), None)
        server_received = message.payload.get("received_at")
        if sent is None or server_received is None:
            return  # älterer Server ohne received_at
        try:
            sample = clock_sample(
                parse_time(sent),
                parse_time(server_received),
                parse_time(message.timestamp),
                parse_time(received),
            )
        except ClockError as error:
            log.debug("Uhrzeitmessung verworfen: %s", error)
            return
        self.clock.add(sample)

    async def _run_connect_hooks(self) -> None:
        for hook in list(self.on_connect):
            try:
                await hook()
            except ConnectionError as error:
                log.warning("Rückruf nach Verbindung abgebrochen: %s", error)
                return
            except Exception:
                log.exception("Rückruf nach Verbindung fehlgeschlagen")

    async def _receive_loop(self, connection: LineConnection):
        silence_limit = self.heartbeat_interval * 3

        while True:
            try:
                message = await connection.receive(silence_limit)
            except TimeoutError as error:
                raise ConnectionError(
                    f"Keine Antwort vom Core seit {silence_limit} s"
                ) from error
            except ProtocolError as error:
                log.warning("Ungültige Nachricht vom Core: %s", error)
                continue

            if message is None:
                raise ConnectionError("Core hat die Verbindung geschlossen.")

            if message.type == MessageType.TASK_ASSIGN:
                job = asyncio.create_task(
                    self._execute_task(connection, message.payload)
                )
                self._task_jobs.add(job)
                job.add_done_callback(self._task_jobs.discard)
            elif message.type == MessageType.HEARTBEAT_ACK:
                self._handle_heartbeat_ack(message)
            elif message.type == MessageType.ERROR:
                log.warning("Core meldet Fehler: %s", message.payload)

    async def _session(self, connection: LineConnection):
        """Läuft, bis die Verbindung abbricht oder ``stop`` aufgerufen wird."""
        self.connection = connection
        self.connected.set()
        self.session_count += 1

        self._pending_heartbeats.clear()
        if self.on_connect:
            job = asyncio.create_task(self._run_connect_hooks())
            self._task_jobs.add(job)
            job.add_done_callback(self._task_jobs.discard)
        loops = [
            asyncio.create_task(self._heartbeat_loop(connection)),
            asyncio.create_task(self._receive_loop(connection)),
            asyncio.create_task(self.stop_event.wait()),
        ]
        try:
            done, _ = await asyncio.wait(loops, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if not task.cancelled() and task.exception():
                    raise task.exception()
        finally:
            self.connected.clear()
            self.connection = None
            for task in loops:
                task.cancel()
            await asyncio.gather(*loops, return_exceptions=True)
            await connection.close()

    async def _connect_or_stop(self) -> LineConnection | None:
        """Verbindet; bricht sofort ab, wenn ``stop`` aufgerufen wird (None)."""
        connect = asyncio.create_task(self._connect())
        stopper = asyncio.create_task(self.stop_event.wait())
        try:
            await asyncio.wait({connect, stopper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stopper.cancel()
            if not connect.done():
                connect.cancel()
            await asyncio.gather(stopper, connect, return_exceptions=True)
        if connect.cancelled():
            return None
        if self.stop_event.is_set() and connect.exception() is None:
            await connect.result().close()
            return None
        return connect.result()  # wirft den Verbindungsfehler weiter

    def next_delay(self, attempt: int) -> float:
        """Backoff mit Zufallsanteil, damit Knoten nicht gleichzeitig neu verbinden."""
        base = min(
            self.reconnect_min_delay * 2 ** max(attempt - 1, 0),
            self.reconnect_max_delay,
        )
        return base * random.uniform(0.8, 1.0)

    async def run(self) -> None:
        """Verbindet sich dauerhaft mit dem Core, bis ``stop`` aufgerufen wird."""
        attempt = 0
        log.info("Worker %s, Ziel %s:%s", self.node_id, self.host, self.port)

        while not self.stop_event.is_set():
            try:
                connection = await self._connect_or_stop()
                if connection is None:
                    break
                log.info(
                    "Registriert als %s bei %s:%s", self.node_id, self.host, self.port
                )
                attempt = 0
                await self._session(connection)
            except (ConnectionError, OSError, TimeoutError) as error:
                log.warning("Verbindung verloren/fehlgeschlagen: %r", error)

            if self.stop_event.is_set():
                break

            attempt += 1
            delay = self.next_delay(attempt)
            log.info("Neuer Verbindungsversuch in %.1f s.", delay)
            try:
                await asyncio.wait_for(self.stop_event.wait(), delay)
            except TimeoutError:
                pass

        for job in list(self._task_jobs):
            job.cancel()
        await asyncio.gather(*self._task_jobs, return_exceptions=True)
        log.info("Worker beendet.")

    def stop(self) -> None:
        self.stop_event.set()
