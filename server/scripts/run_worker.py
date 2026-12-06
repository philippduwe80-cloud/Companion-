import argparse
import asyncio
import json
import platform
from pathlib import Path


def available_ram_mb():
    meminfo = Path("/proc/meminfo")

    if not meminfo.exists():
        return None

    for line in meminfo.read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return round(int(line.split()[1]) / 1024)

    return None


class WorkerAgent:
    def __init__(
        self,
        node_id,
        device_model,
        host,
        port,
        capabilities,
    ):
        self.node_id = node_id
        self.device_model = device_model
        self.host = host
        self.port = port
        self.capabilities = capabilities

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

    def registration_payload(self):
        return {
            "node_id": self.node_id,
            "device_model": self.device_model,
            "architecture": platform.machine(),
            "capabilities": [
                {
                    "name": name,
                    "installed": True,
                    "loaded": True,
                }
                for name in self.capabilities
            ],
        }

    def resource_snapshot(self):
        return {
            "ram_available_mb": available_ram_mb(),
        }

    async def heartbeat_loop(self):
        while True:
            await self.send({
                "type": "heartbeat",
                "payload": {
                    "resources": self.resource_snapshot(),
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

            if message_type == "ping":
                await self.send({
                    "type": "pong",
                    "payload": {},
                })

            elif message_type == "error":
                print("[WORKER] Core meldet Fehler:", payload)

            elif message_type == "task_assign":
                print(
                    "[WORKER] Aufgabenverteilung ist noch "
                    "nicht implementiert."
                )

            else:
                print("[WORKER] Nachricht vom Core:", message)

    async def run(self):
        print(
            f"[WORKER] Verbinde mit Core "
            f"{self.host}:{self.port}"
        )

        self.reader, self.writer = await asyncio.open_connection(
            self.host,
            self.port,
        )

        await self.send({
            "type": "register",
            "payload": self.registration_payload(),
        })

        raw = await asyncio.wait_for(
            self.reader.readline(),
            timeout=10,
        )

        if not raw:
            raise ConnectionError("Keine Registrierungsantwort erhalten.")

        response = json.loads(raw)

        if response.get("type") != "registered":
            raise ConnectionError(
                f"Registrierung abgelehnt: {response}"
            )

        if not response.get("payload", {}).get("accepted"):
            raise ConnectionError("Core hat Worker nicht akzeptiert.")

        print(
            f"[WORKER] Registriert als {self.node_id}"
        )

        print(
            f"[WORKER] Fähigkeiten: {self.capabilities}"
        )

        heartbeat_task = asyncio.create_task(
            self.heartbeat_loop()
        )

        try:
            await self.receive_loop()

        finally:
            heartbeat_task.cancel()

            await asyncio.gather(
                heartbeat_task,
                return_exceptions=True,
            )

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

    parser.add_argument(
        "--capabilities",
        default="worker_agent",
        help="Kommagetrennte Liste deklarierter Fähigkeiten",
    )

    args = parser.parse_args()

    capabilities = [
        item.strip()
        for item in args.capabilities.split(",")
        if item.strip()
    ]

    worker = WorkerAgent(
        node_id=args.node_id,
        device_model=args.device_model,
        host=args.host,
        port=args.port,
        capabilities=capabilities,
    )

    await worker.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[WORKER] Beendet.")
    except (ConnectionError, OSError, asyncio.TimeoutError) as error:
        print(f"[WORKER] Verbindungsfehler: {error}")
