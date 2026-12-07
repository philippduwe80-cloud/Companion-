import asyncio

import pytest

from companion.core.bus import EventBus
from companion.core.events import Event


def test_event_validation():
    with pytest.raises(ValueError):
        Event(source="", name="x")
    with pytest.raises(ValueError):
        Event(source="a", name="x", confidence=1.5)
    event = Event(source="a", name="x", payload={"k": 1}, confidence=0.5)
    data = event.to_dict()
    assert data["schema_version"] == 1
    assert data["confidence"] == 0.5
    assert data["created_at"].endswith("+00:00")


def test_publish_to_named_and_wildcard(run):
    async def scenario():
        bus = EventBus()
        named = bus.subscribe("system.startup")
        everything = bus.subscribe("*")
        other = bus.subscribe("other")

        event = Event(source="core", name="system.startup")
        await bus.publish(event)

        assert named.get_nowait() is event
        assert everything.get_nowait() is event
        assert other.empty()

    run(scenario())


def test_full_queue_drops_oldest_without_blocking(run):
    async def scenario():
        bus = EventBus()
        queue = bus.subscribe("e", maxsize=2)
        for i in range(5):
            await asyncio.wait_for(
                bus.publish(Event(source="t", name="e", payload={"i": i})), 1
            )
        assert bus.dropped == 3
        assert [queue.get_nowait().payload["i"] for _ in range(2)] == [3, 4]

    run(scenario())


def test_unsubscribe(run):
    async def scenario():
        bus = EventBus()
        queue = bus.subscribe("e")
        bus.unsubscribe("e", queue)
        bus.unsubscribe("e", queue)  # zweimal ist unschädlich
        assert bus.subscriber_count("e") == 0
        await bus.publish(Event(source="t", name="e"))
        assert queue.empty()

    run(scenario())
