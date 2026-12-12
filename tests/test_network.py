"""Integrationstests: echter Server und Worker über localhost (Mock-Hardware)."""

import asyncio
import json

import pytest

from companion.core.bus import EventBus
from companion.core.registry import WorkerRegistry
from companion.core.tasks import TaskManager
from companion.device.protocol import Message, encode
from companion.device.server import WorkerServer
from companion.device.worker import WorkerAgent
from companion.voice.schema import AudioLevel

from .conftest import wait_until


class Stack:
    """Server mit Registry, TaskManager und Bus auf einem freien Port."""

    def __init__(self, heartbeat_timeout=5.0, port=0):
        self.bus = EventBus()
        self.events = self.bus.subscribe("*", maxsize=1000)
        self.registry = WorkerRegistry()
        self.tasks = TaskManager(self.registry)
        self.server = WorkerServer(
            self.registry,
            self.tasks,
            self.bus,
            host="127.0.0.1",
            port=port,
            heartbeat_timeout=heartbeat_timeout,
        )

    async def start(self):
        await self.server.start()
        return self.server.bound_port

    def event_names(self):
        names = []
        while not self.events.empty():
            names.append(self.events.get_nowait().name)
        return names


def make_worker(port, node_id="w1", **kwargs):
    options = dict(
        heartbeat_interval=0.1,
        connect_timeout=1.0,
        reconnect_min_delay=0.05,
        reconnect_max_delay=0.2,
    )
    options.update(kwargs)
    return WorkerAgent(node_id, "Mock", "127.0.0.1", port, **options)


async def raw_client(port):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)

    async def send(message_type, payload, source="raw"):
        writer.write(encode(Message(type=message_type, source=source, payload=payload)))
        await writer.drain()

    async def recv(timeout=2.0):
        line = await asyncio.wait_for(reader.readline(), timeout)
        return json.loads(line) if line else None

    return reader, writer, send, recv


def test_register_heartbeat_and_task_roundtrip(run):
    async def scenario():
        stack = Stack()
        port = await stack.start()
        worker = make_worker(port)
        runner = asyncio.create_task(worker.run())

        await asyncio.wait_for(worker.connected.wait(), 2)
        await wait_until(lambda: stack.registry.workers["w1"].resources)

        task = await stack.tasks.submit_task("worker_agent", "test", {"a": 1})
        await wait_until(lambda: task.status == "completed")
        assert task.result["received_parameters"] == {"a": 1}

        unknown = await stack.tasks.submit_task("worker_agent", "nope")
        await wait_until(lambda: unknown.status == "failed")
        assert "Unbekannter Aufgabentyp" in unknown.result["error"]

        level = AudioLevel.now(
            sensor="w1/mic0", rms_dbfs=-30.0, peak_dbfs=-12.0, window_ms=1000.0
        )
        await worker.send_event("audio.level", level.to_data(), confidence=0.9)
        await worker.send_event("custom.thing", {"db": -30})  # kein Sensorschema
        seen = set()
        await wait_until(
            lambda: (
                seen.update(stack.event_names())
                or {"audio.level", "custom.thing"} <= seen
            )
        )

        worker.stop()
        await runner
        await wait_until(lambda: stack.registry.workers["w1"].status == "disconnected")
        await stack.server.stop()

    run(scenario())


def test_worker_reconnects_after_server_restart(run):
    async def scenario():
        stack = Stack()
        port = await stack.start()
        worker = make_worker(port)
        runner = asyncio.create_task(worker.run())
        await asyncio.wait_for(worker.connected.wait(), 2)

        await stack.server.stop()
        await wait_until(lambda: not worker.connected.is_set())

        # Kurz ohne Server: Worker muss weiterlaufen und es erneut versuchen.
        await asyncio.sleep(0.3)
        assert not runner.done()

        restarted = Stack(port=port)
        await restarted.start()
        await asyncio.wait_for(worker.connected.wait(), 3)
        assert worker.session_count == 2
        assert restarted.registry.workers["w1"].status == "online"

        worker.stop()
        await runner
        await restarted.server.stop()

    run(scenario())


def test_worker_keeps_retrying_when_server_absent(run):
    async def scenario():
        stack = Stack()
        port = await stack.start()
        await stack.server.stop()  # Port ist jetzt frei, niemand hört zu

        worker = make_worker(port)
        runner = asyncio.create_task(worker.run())
        await asyncio.sleep(0.5)
        assert not runner.done() and worker.session_count == 0

        late = Stack(port=port)
        await late.start()
        await asyncio.wait_for(worker.connected.wait(), 3)

        worker.stop()
        await runner
        await late.server.stop()

    run(scenario())


def test_stale_connection_is_replaced_on_reregistration(run, caplog):
    caplog.set_level("WARNING", logger="companion.device.server")

    async def scenario():
        stack = Stack(heartbeat_timeout=30)
        port = await stack.start()

        # Simuliert einen Worker, dessen alte Verbindung halb offen hängt.
        reader, writer, send, recv = await raw_client(port)
        await send(
            "register",
            {
                "node_id": "w1",
                "device_model": "Mock",
                "architecture": "x",
                "capabilities": [],
            },
            source="w1",
        )
        assert (await recv())["type"] == "registered"

        worker = make_worker(port)
        runner = asyncio.create_task(worker.run())
        await asyncio.wait_for(worker.connected.wait(), 2)

        # Alte Verbindung wurde vom Server geschlossen.
        assert await asyncio.wait_for(reader.read(), 2) == b""
        assert stack.registry.workers["w1"].connect_count == 2
        assert stack.registry.workers["w1"].status == "online"
        assert "ersetzt bestehende Verbindung" in caplog.text
        writer.close()

        worker.stop()
        await runner
        await stack.server.stop()

    run(scenario())


def test_server_drops_silent_connection(run):
    async def scenario():
        stack = Stack(heartbeat_timeout=0.3)
        port = await stack.start()
        reader, writer, send, recv = await raw_client(port)
        await send(
            "register",
            {
                "node_id": "quiet",
                "device_model": "Mock",
                "architecture": "x",
                "capabilities": [],
            },
            source="quiet",
        )
        assert (await recv())["type"] == "registered"

        # Keine Heartbeats -> Server trennt nach Timeout.
        assert await asyncio.wait_for(reader.read(), 2) == b""
        assert stack.registry.workers["quiet"].status == "disconnected"
        assert "worker.disconnected" in stack.event_names()
        writer.close()
        await stack.server.stop()

    run(scenario())


def test_worker_detects_unresponsive_server(run):
    """Halb offene Verbindung: Server antwortet nach Registrierung nicht mehr."""

    async def scenario():
        sessions = []

        async def mute_server(reader, writer):
            sessions.append(writer)
            await reader.readline()
            writer.write(
                encode(
                    Message(
                        type="registered", source="fake", payload={"accepted": True}
                    )
                )
            )
            await writer.drain()
            await asyncio.sleep(10)  # liest nichts mehr, sendet keine Acks

        server = await asyncio.start_server(mute_server, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        worker = make_worker(port)
        runner = asyncio.create_task(worker.run())

        # Der Worker muss die stumme Verbindung verwerfen und sich erneut
        # registrieren. session_count zählt erst nach erfolgreicher
        # Registrierung, daher darauf warten (nicht auf len(sessions)).
        await wait_until(lambda: worker.session_count >= 2, timeout=5)
        assert len(sessions) >= 2

        worker.stop()
        await runner
        for writer in sessions:
            writer.close()
        server.close()

    run(scenario())


def test_invalid_messages_get_error_and_connection_survives(run):
    async def scenario():
        stack = Stack()
        port = await stack.start()
        reader, writer, send, recv = await raw_client(port)

        writer.write(b'{"source":"x","name":"legacy"}\n')  # altes Format
        await writer.drain()
        assert (await recv())["type"] == "error"

        await send("heartbeat", {})  # vor Registrierung
        assert "vor Registrierung" in (await recv())["payload"]["message"]

        await send(
            "register", {"node_id": "", "device_model": "M", "architecture": "x"}
        )
        assert (await recv())["type"] == "error"

        await send(
            "register",
            {
                "node_id": "r1",
                "device_model": "M",
                "architecture": "x",
                "capabilities": [],
            },
            source="r1",
        )
        assert (await recv())["type"] == "registered"

        await send("heartbeat", {}, source="spoofed")
        assert "passt nicht" in (await recv())["payload"]["message"]

        await send(
            "task_result",
            {"task_id": "missing", "status": "completed", "result": {}},
            source="r1",
        )
        assert "Unbekannte Aufgabe" in (await recv())["payload"]["message"]

        await send("event", {"name": "audio.level", "data": {"db": -30}}, source="r1")
        error = (await recv())["payload"]["message"]
        assert error.startswith("audio.level:") and "Unbekannte Felder" in error

        await send("heartbeat", {}, source="r1")
        assert (await recv())["type"] == "heartbeat_ack"

        writer.close()
        await stack.server.stop()

    run(scenario())


def test_unexpected_server_bug_does_not_kill_connection(run, monkeypatch):
    async def scenario():
        stack = Stack()
        port = await stack.start()

        def broken(*_args):
            raise KeyError("bug")

        monkeypatch.setattr(stack.tasks, "handle_status", broken)
        reader, writer, send, recv = await raw_client(port)
        await send(
            "register",
            {
                "node_id": "r1",
                "device_model": "M",
                "architecture": "x",
                "capabilities": [],
            },
            source="r1",
        )
        await recv()
        await send("task_status", {"task_id": "t", "status": "running"}, source="r1")
        assert (await recv())["payload"]["message"] == "Interner Fehler."
        await send("heartbeat", {}, source="r1")
        assert (await recv())["type"] == "heartbeat_ack"
        writer.close()
        await stack.server.stop()

    run(scenario())


@pytest.mark.parametrize("attempt", [1, 2, 3, 10])
def test_backoff_bounds(attempt):
    worker = make_worker(1, reconnect_min_delay=1, reconnect_max_delay=30)
    delay = worker.next_delay(attempt)
    expected = min(2 ** (attempt - 1), 30)
    assert 0.8 * expected <= delay <= expected


def test_worker_stop_interrupts_pending_connect(run):
    # Ein Server, der nie antwortet: Registrierung wartet bis connect_timeout.
    async def scenario():
        async def silent(reader, writer):
            await asyncio.sleep(30)

        server = await asyncio.start_server(silent, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        worker = make_worker(port, connect_timeout=10.0)
        job = asyncio.create_task(worker.run())
        await asyncio.sleep(0.2)
        loop = asyncio.get_running_loop()
        started = loop.time()
        worker.stop()
        await asyncio.wait_for(job, 2)
        server.close()
        return loop.time() - started

    assert run(scenario()) < 1.0
