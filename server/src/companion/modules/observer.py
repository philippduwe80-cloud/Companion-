import asyncio

from companion.core.module import CompanionModule


class ObserverModule(CompanionModule):
    def __init__(self, bus):
        super().__init__("observer", bus)
        self.queue = bus.subscribe("*")

    async def run(self):
        while not self.stop_event.is_set():
            try:
                event = await asyncio.wait_for(
                    self.queue.get(),
                    timeout=1
                )

                print(
                    f"[OBSERVER] {event.source} -> "
                    f"{event.name}: {event.payload}"
                )

            except asyncio.TimeoutError:
                continue
