import asyncio
import json

from companion.core.events import Event


class WorkerConnection:
    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self.node_id = None
        self.outgoing = asyncio.Queue()
        self.connected = True
        self.writer_task = None

    async def send(self, message):
        if not self.connected:
            raise ConnectionError("Worker-Verbindung ist geschlossen.")

        await self.outgoing.put(message)

    async def writer_loop(self):
        try:
            while self.connected:
                message = await self.outgoing.get()

                raw = (
                    json.dumps(message, separators=(",", ":")) + "\n"
                ).encode("utf-8")

                self.writer.write(raw)
                await self.writer.drain()

        except (ConnectionError, asyncio.CancelledError):
            raise

    async def close(self):
        self.connected = False

        if self.writer_task and not self.writer_task.done():
            self.writer_task.cancel()
            await asyncio.gather(
                self.writer_task,
                return_exceptions=True
            )

        self.writer.close()

        try:
            await self.writer.wait_closed()
        except (ConnectionError, OSError):
            pass


class WorkerServer:
    def __init__(
        self,
        registry,
        bus=None,
        host="0.0.0.0",
        port=8765,
        task_manager=None,
    ):
        self.registry = registry
        self.task_manager = task_manager
        self.bus = bus
        self.host = host
        self.port = port
        self.server = None

    async def start(self):
        self.server = await asyncio.start_server(
            self.handle_client,
            self.host,
            self.port,
            limit=1024 * 1024,
        )

        addresses = ", ".join(
            str(sock.getsockname())
            for sock in self.server.sockets
        )

        print(f"[NETWORK] Worker-Server aktiv: {addresses}")

    async def handle_client(self, reader, writer):
        peer = writer.get_extra_info("peername")
        connection = WorkerConnection(reader, writer)

        connection.writer_task = asyncio.create_task(
            connection.writer_loop()
        )

        print(f"[NETWORK] Neue Verbindung: {peer}")

        try:
            while True:
                raw = await reader.readline()

                if not raw:
                    break

                try:
                    message = json.loads(raw)

                    if not isinstance(message, dict):
                        raise ValueError("Nachricht muss ein JSON-Objekt sein.")

                    message_type = message.get("type")
                    payload = message.get("payload", {})

                    if not isinstance(payload, dict):
                        raise ValueError("payload muss ein Objekt sein.")

                    if message_type == "register":
                        if connection.node_id is not None:
                            raise ValueError(
                                "Worker ist bereits registriert."
                            )

                        record = self.registry.register(
                            payload,
                            connection,
                        )

                        connection.node_id = record.node_id

                        await connection.send({
                            "type": "registered",
                            "payload": {
                                "node_id": record.node_id,
                                "accepted": True,
                            },
                        })


                    elif message_type == "heartbeat":
                        if connection.node_id is None:
                            raise ValueError(
                                "Heartbeat vor Registrierung."
                            )

                        self.registry.heartbeat(
                            connection.node_id,
                            payload.get("resources", {}),
                        )

                    elif message_type == "task_status":
                        if connection.node_id is None:
                            raise ValueError(
                                "Statusmeldung vor Registrierung."
                            )

                        if self.task_manager is None:
                            raise ValueError(
                                "Keine Aufgabenverwaltung vorhanden."
                            )

                        self.task_manager.handle_status(
                            connection.node_id,
                            payload,
                        )

                    elif message_type == "task_result":
                        if connection.node_id is None:
                            raise ValueError(
                                "Ergebnis vor Registrierung."
                            )

                        if self.task_manager is None:
                            raise ValueError(
                                "Keine Aufgabenverwaltung vorhanden."
                            )

                        self.task_manager.handle_result(
                            connection.node_id,
                            payload,
                        )

                    elif message_type == "event":
                        if connection.node_id is None:
                            raise ValueError(
                                "Ereignis vor Registrierung."
                            )

                        if self.bus is None:
                            continue

                        name = payload.get("name")
                        event_payload = payload.get("data", {})

                        if not isinstance(name, str):
                            raise ValueError("event name fehlt.")

                        if not isinstance(event_payload, dict):
                            raise ValueError(
                                "event data muss ein Objekt sein."
                            )

                        await self.bus.publish(
                            Event(
                                source=connection.node_id,
                                name=name,
                                payload=event_payload,
                            )
                        )

                    else:
                        raise ValueError(
                            f"Unbekannter Nachrichtentyp: {message_type}"
                        )

                except (
                    ValueError,
                    TypeError,
                    json.JSONDecodeError,
                ) as error:
                    print(f"[NETWORK] Ungültige Nachricht: {error}")

                    await connection.send({
                        "type": "error",
                        "payload": {"message": str(error)},
                    })

        except (ConnectionError, OSError):
            pass

        finally:
            if connection.node_id:
                self.registry.disconnect(
                    connection.node_id,
                    connection,
                )

            await connection.close()
            print(f"[NETWORK] Verbindung beendet: {peer}")

    async def stop(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()

        print("[NETWORK] Worker-Server beendet.")
