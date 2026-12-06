import asyncio
import json
import time

from datetime import datetime, timezone
from uuid import uuid4

NODE_ID = "nord2-02"
HOST = "192.168.2.101"
PORT = 8765

HEARTBEAT_INTERVAL = 5
MAX_RECONNECT_DELAY = 30


async def connected_session():
    reader, writer = await asyncio.open_connection(HOST, PORT)

    print(f"[NETWORK] Verbunden mit {HOST}:{PORT}")

    connected_at = time.monotonic()
    sequence = 0

    try:
        while True:
            sequence += 1

            event = {
                "source": NODE_ID,
                "name": "device.heartbeat",
                "payload": {
                    "status": "online",
                    "sequence": sequence
                },
                "event_id": str(uuid4()),
                "created_at": datetime.now(timezone.utc).isoformat()
            }

            writer.write(
                (json.dumps(event) + "\n").encode("utf-8")
            )
            await writer.drain()

            response = await asyncio.wait_for(
                reader.readline(),
                timeout=5
            )

            if not response:
                raise ConnectionError("Server hat Verbindung geschlossen.")

            result = json.loads(response)

            if not result.get("ok"):
                raise RuntimeError(f"Serverfehler: {result}")

            print(
                f"[NETWORK] Heartbeat {sequence} bestätigt."
            )

            await asyncio.sleep(HEARTBEAT_INTERVAL)

    finally:
        writer.close()

        try:
            await writer.wait_closed()
        except OSError:
            pass

    return connected_at


async def main():
    reconnect_delay = 1

    print(f"[NODE] Companion-Knoten {NODE_ID}")
    print(f"[NODE] Zielserver: {HOST}:{PORT}")

    while True:
        connected_at = None

        try:
            connected_at = time.monotonic()
            await connected_session()

        except (
            OSError,
            ConnectionError,
            asyncio.TimeoutError,
            json.JSONDecodeError,
            RuntimeError
        ) as error:

            print(f"[NETWORK] Verbindung verloren: {error}")

        if connected_at is not None:
            duration = time.monotonic() - connected_at

            if duration >= 30:
                reconnect_delay = 1

        print(
            f"[NETWORK] Neuer Verbindungsversuch in "
            f"{reconnect_delay} Sekunden."
        )

        await asyncio.sleep(reconnect_delay)

        reconnect_delay = min(
            reconnect_delay * 2,
            MAX_RECONNECT_DELAY
        )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[NODE] Netzwerkdienst beendet.")
