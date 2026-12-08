"""Gemeinsame Hilfen für die Tests. Keine Hardware, kein Netzwerk außer localhost."""

import asyncio

import pytest


@pytest.fixture
def run():
    """Führt eine Coroutine mit Gesamt-Timeout aus (ohne pytest-asyncio)."""

    def _run(coro, timeout: float = 20.0):
        return asyncio.run(asyncio.wait_for(coro, timeout))

    return _run


async def wait_until(predicate, timeout: float = 5.0, interval: float = 0.02):
    """Wartet, bis ``predicate()`` wahr ist, sonst AssertionError."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("Bedingung nicht rechtzeitig erfüllt")
        await asyncio.sleep(interval)
