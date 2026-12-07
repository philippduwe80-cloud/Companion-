"""Beispielmodul: veröffentlicht regelmäßig ``system.heartbeat``."""

import asyncio

from companion.core.events import Event
from companion.core.module import CompanionModule


class HeartbeatModule(CompanionModule):
    def __init__(self, bus, interval: float = 5.0):
        super().__init__("heartbeat", bus)
        self.interval = interval

    async def run(self):
        while not self.stop_event.is_set():
            await self.bus.publish(
                Event(
                    source=self.name,
                    name="system.heartbeat",
                    payload={"status": "alive"},
                )
            )
            try:
                await asyncio.wait_for(self.stop_event.wait(), self.interval)
            except TimeoutError:
                pass
