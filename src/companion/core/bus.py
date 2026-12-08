"""Asynchroner In-Process-Event-Bus (Publish/Subscribe).

Jeder Abonnent erhält eine eigene begrenzte Queue. Ist eine Queue voll, wird
das älteste Ereignis verworfen, damit ein langsamer Abonnent weder den
Herausgeber noch andere Abonnenten blockiert.
"""

import asyncio
import logging
from collections import defaultdict

from .events import Event

log = logging.getLogger(__name__)

WILDCARD = "*"


class EventBus:
    def __init__(self):
        self._subscribers: dict[str, list[asyncio.Queue]] = defaultdict(list)
        self.dropped = 0

    def subscribe(self, event_name: str, maxsize: int = 100) -> asyncio.Queue:
        """Abonniert ein Ereignis per Name oder alle Ereignisse mit ``"*"``."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._subscribers[event_name].append(queue)
        return queue

    def unsubscribe(self, event_name: str, queue: asyncio.Queue) -> None:
        subscribers = self._subscribers.get(event_name, [])

        if queue in subscribers:
            subscribers.remove(queue)

        if not subscribers:
            self._subscribers.pop(event_name, None)

    def subscriber_count(self, event_name: str) -> int:
        return len(self._subscribers.get(event_name, []))

    async def publish(self, event: Event) -> None:
        """Verteilt ein Ereignis an alle passenden Abonnenten, ohne zu blockieren."""
        queues = list(self._subscribers.get(event.name, []))
        if event.name != WILDCARD:
            queues += self._subscribers.get(WILDCARD, [])

        for queue in queues:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                self.dropped += 1
                log.warning(
                    "Queue voll, ältestes Ereignis verworfen (%s, gesamt %d)",
                    event.name,
                    self.dropped,
                )
            queue.put_nowait(event)
