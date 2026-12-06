import asyncio

from companion.core.events import Event
from companion.core.module import CompanionModule


class HeartbeatModule(CompanionModule):
    def __init__(self, bus):
        super().__init__("heartbeat", bus)

    async def run(self):
        while not self.stop_event.is_set():
            event = Event(
                source=self.name,
                name="system.heartbeat",
                payload={"status": "alive"}
            )

            await self.bus.publish(event)
            await asyncio.sleep(5)
