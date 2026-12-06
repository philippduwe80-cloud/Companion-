import argparse
import asyncio
import json
import platform
from datetime import datetime, timezone


class WorkerAgent:
    def __init__(self, node_id, device_model, host, port):
        self.node_id = node_id
        self.device_model = device_model
        self.host = host
        self.port = port

        self.reader = None
        self.writer = None
        self.write_lock = asyncio.Lock()

    async def send(self, message):
        raw = (
            json.dumps(message, separators=(",", ":")) + "\n"
        ).encode("utf-8")

        async with self.write_lock:
            self.writer.write(raw)
            await self.writer.drain()

    async def report_status(self, task_id, status):
        await self.send({
            "type": "task_status",
            "payload": {
                "task_id": task_id,
                "status": status,
            },
        })

    async def execute_task(self, payload):
        task_id = payload.get("task_id")
        task_type = payload.get("task_type")
        parameters = payload.get("parameters", {})

        if not isinstance(task_id, str):
            print("[WORKER] Aufgabe ohne gültige ID verworfen.")
            return

        print(f"\n[WORKER] Aufgabe erhalten: {task_id}")
        print(f"[WORKER] Typ: {task_type}")

        await self.report_status(task_id, "accepted")
        await self.report_status(task_id, "running")

        if task_type == "test":
            result = {
                "message": "Aufgabe erfolgreich ausgeführt.",
                "worker_id": self.node_id,
                "received_parameters": parameters,
                "executed_at": datetime.now(
                    timezone.utc
                ).isoformat(),
            }
            status = "completed"

        else:
            result = {
                "error": f"Unbekannter Aufgabentyp: {task_type}"
            }
            status = "failed"

        await self.send({
            "type": "task_result",
            "payload": {
                "task_id": task_id,
                "status": status,
                "result": result,
            },
        })

        print(f"[WORKER] Ergebnis übermittelt: {task_id}\n")

    async def heartbeat_loop(self):
        while True:
            await self.send({
                "type": "heartbeat",
                "payload": {
                    "resources": {}
                },
            })
            await asyncio.sleep(5)

    async def receive_loop(self):
        while True:
            raw = await self.reader.readline()

            if not raw:
                raise ConnectionError("Verbindung zum Core verloren.")

            message = json.loads(raw)
            message_type = message.get("type")
            payload = message.get("payload", {})

            if message_type == "task_assign":
                await self.execute_task(payload)

            elif message_type == "ping":
                await self.send({
                    "type": "pong",
                    "payload": {},
                })

            elif message_type == "error":
                print("[WORKER] Core-Fehler:", payload)

            else:
                print("[WORKER] Nachricht vom Core:", message)

    async def run(self):
        print(f"[WORKER] Verbinde mit {self.host}:{self.port}")

        self.reader, self.writer = await asyncio.open_connection(
            self.host,
            self.port,
        )

        await self.send({
            "type": "register",
            "payload": {
                "node_id": self.node_id,
                "device_model": self.device_model,
                "architecture": platform.machine(),
                "capabilities": [
                    {
                        "name": "worker_agent",
                        "installed": True,
                        "loaded": True,
                    }
                ],
            },
        })

        raw = await asyncio.wait_for(
            self.reader.readline(),
            timeout=10,
        )

        if not raw:
            raise ConnectionError("Keine Registrierungsantwort erhalten.")

        response = json.loads(raw)

        if response.get("type") != "registered":
            raise ConnectionError(f"Registrierung fehlgeschlagen: {response}")

        if not response.get("payload", {}).get("accepted"):
            raise ConnectionError("Registrierung abgelehnt.")

        print(f"[WORKER] Registriert als {self.node_id}")

        heartbeat = asyncio.create_task(self.heartbeat_loop())

        try:
            await self.receive_loop()

        finally:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)

            self.writer.close()

            try:
                await self.writer.wait_closed()
            except (ConnectionError, OSError):
                pass


async def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--node-id", required=True)
    parser.add_argument("--device-model", required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=8765)

    args = parser.parse_args()

    worker = WorkerAgent(
        args.node_id,
        args.device_model,
        args.host,
        args.port,
    )

    await worker.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[WORKER] Beendet.")
    except (ConnectionError, OSError, asyncio.TimeoutError) as error:
        print(f"[WORKER] Verbindungsfehler: {error}")
