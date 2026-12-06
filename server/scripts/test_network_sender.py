import asyncio
import json
import sys

from datetime import datetime, timezone
from uuid import uuid4


async def main():
    host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    port = 8765

    print(f"[SENDER] Verbinde mit {host}:{port}")

    reader, writer = await asyncio.open_connection(host, port)

    event = {
        "source": "nord2-02",
        "name": "device.test",
        "payload": {
            "message": "Hallo vom zweiten Companion-Knoten",
            "temperature": 24.5,
            "status": "online"
        },
        "event_id": str(uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat()
    }

    writer.write(
        (json.dumps(event) + "\n").encode("utf-8")
    )

    await writer.drain()

    response = await reader.readline()
    print("[SENDER] Antwort:", response.decode().strip())

    writer.close()
    await writer.wait_closed()


if __name__ == "__main__":
    asyncio.run(main())
