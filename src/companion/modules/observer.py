"""Beispielmodul: protokolliert alle Ereignisse des Event-Bus."""

import asyncio
import logging

from companion.core.module import CompanionModule

# Häufige Sensordaten nur auf DEBUG, sonst läuft das Log voll.
QUIET_EVENTS = frozenset(
    {
        "audio.level",
        "vision.person",
        "vision.pose",
        "spatial.person",
        "spatial.presence",
    }
)


class ObserverModule(CompanionModule):
    def __init__(self, bus, level: int = logging.DEBUG):
        super().__init__("observer", bus)
        # Abonnement im Konstruktor, damit kein Ereignis vor dem Start verloren geht.
        self.queue = bus.subscribe("*")
        self.level = level
        self.seen = 0

    async def run(self):
        while not self.stop_event.is_set():
            try:
                event = await asyncio.wait_for(self.queue.get(), timeout=1)
            except TimeoutError:
                continue

            self.seen += 1
            self.log.log(
                logging.DEBUG if event.name in QUIET_EVENTS else self.level,
                "%s -> %s: %s",
                event.source,
                event.name,
                event.payload,
            )
