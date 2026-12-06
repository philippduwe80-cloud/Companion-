import asyncio
from collections import defaultdict

from .events import Event


class EventBus:
    def __init__(self):
        self._subscribers = defaultdict(list)

    def subscribe(self, event_name: str, maxsize: int = 100):
        queue = asyncio.Queue(maxsize=maxsize)
        self._subscribers[event_name].append(queue)
        return queue

    def unsubscribe(self, event_name: str, queue):
        subscribers = self._subscribers[event_name]

        if queue in subscribers:
            subscribers.remove(queue)

        if not subscribers:
            self._subscribers.pop(event_name, None)

    async def publish(self, event: Event):
        queues = (
            list(self._subscribers.get(event.name, []))
            + list(self._subscribers.get("*", []))
        )

        for queue in queues:
            await queue.put(event)
