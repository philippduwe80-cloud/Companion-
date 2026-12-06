import asyncio

from companion.core.bus import EventBus
from companion.core.events import Event


async def main():
    bus = EventBus()

    core_queue = bus.subscribe("system.startup")
    observer_queue = bus.subscribe("*")

    event = Event(
        source="core",
        name="system.startup",
        payload={"node_id": "nord2-01"}
    )

    await bus.publish(event)

    received_core = await asyncio.wait_for(core_queue.get(), 1)
    received_observer = await asyncio.wait_for(observer_queue.get(), 1)

    print("COMPANION EVENT BUS TEST")
    print("=======================")
    print("Core received:", received_core.name)
    print("Observer received:", received_observer.name)
    print("Source:", received_core.source)
    print("Payload:", received_core.payload)
    print("Event ID:", received_core.event_id)
    print("Timestamp:", received_core.created_at)
    print("=======================")
    print("TEST SUCCESSFUL")


if __name__ == "__main__":
    asyncio.run(main())
