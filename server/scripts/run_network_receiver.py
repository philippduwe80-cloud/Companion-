import argparse
import asyncio

from companion.core.bus import EventBus
from companion.device.network import NetworkEventServer


async def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--node-id", default="nord2-01")

    args = parser.parse_args()

    bus = EventBus()
    queue = bus.subscribe("*")

    server = NetworkEventServer(
        bus,
        host=args.host,
        port=args.port
    )

    await server.start()

    print(f"[NODE] Companion-Knoten {args.node_id}")
    print("[RECEIVER] Warte auf Ereignisse...")

    try:
        while True:
            event = await queue.get()

            print(
                f"[RECEIVER] {event.source} -> "
                f"{event.name}: {event.payload}"
            )

    finally:
        await server.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[RECEIVER] Beendet.")
