"""Tests der Datenschutz-Schalter (M1.7): Datei, Server-Modul, Worker, Audio, CLI."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import textwrap

import pytest

from companion import cli
from companion.config import VoiceConfig, build_config
from companion.core.bus import EventBus
from companion.core.events import Event
from companion.core.privacy import (
    PrivacyError,
    PrivacyStore,
    SensorSwitch,
    parse_states,
)
from companion.core.sensor_schema import parse_sensor_event
from companion.device.bridge import ProcessEventBridge
from companion.device.switched import SwitchedBridge, WorkerPrivacy
from companion.modules.privacy import PrivacyModule
from companion.nodes import ServerNode
from companion.voice.service import VoiceModule
from companion.voice.sources import ParecSource, SyntheticAudioSource

from .conftest import wait_until
from .test_network import Stack, make_worker

# -- Datei und Schalter -------------------------------------------------------


def test_store_defaults_to_on_without_file(tmp_path):
    records = PrivacyStore(tmp_path / "privacy.json").load()
    assert {s: r.enabled for s, r in records.items()} == {
        "camera": True,
        "microphone": True,
    }


@pytest.mark.parametrize(
    "content",
    ["{kaputt", "[]", '{"sensors": {"camera": {"enabled": "nein"}}}', "{}"],
)
def test_store_broken_file_means_everything_off(tmp_path, content):
    path = tmp_path / "privacy.json"
    path.write_text(content)
    records = PrivacyStore(path).load()
    assert not any(r.enabled for r in records.values())


def test_store_update_roundtrip_keeps_other_sensor(tmp_path):
    store = PrivacyStore(tmp_path / "runtime" / "privacy.json")
    store.update({"camera": False}, "cli")
    records = store.load()
    assert records["camera"].enabled is False
    assert records["camera"].by == "cli" and records["camera"].changed_at
    assert records["microphone"].enabled is True
    data = json.loads(store.path.read_text())
    assert data["schema_version"] == 1
    assert not list(store.path.parent.glob(".*.tmp"))
    # Gleicher Wert: Zeitpunkt und Urheber bleiben
    first = records["camera"].changed_at
    store.update({"camera": False}, "dashboard")
    assert store.load()["camera"].changed_at == first
    assert store.load()["camera"].by == "cli"


@pytest.mark.parametrize(
    "data", [None, {"kamera": True}, {"camera": "off"}, {"camera": 0}]
)
def test_parse_states_rejects_invalid(data):
    with pytest.raises(PrivacyError):
        parse_states(data)


def test_switch_wait_for(run):
    async def scenario():
        switch = SensorSwitch("camera", enabled=False)
        stop = asyncio.Event()
        waiter = asyncio.create_task(switch.wait_for(True, stop))
        await asyncio.sleep(0.01)
        assert not waiter.done()
        assert switch.set(True) is True
        assert await waiter is True
        assert switch.set(True) is False
        late = asyncio.create_task(switch.wait_for(False, stop))
        stop.set()
        return await late

    assert run(scenario()) is False


def test_switch_rejects_unknown_sensor():
    with pytest.raises(PrivacyError):
        SensorSwitch("lautsprecher")


# -- Server-Modul -------------------------------------------------------------


class Pushes:
    def __init__(self):
        self.calls = []

    async def __call__(self, states, node_id):
        self.calls.append((states, node_id))


def make_module(tmp_path, poll=0.02):
    bus = EventBus()
    switches = {
        "camera": SensorSwitch("camera"),
        "microphone": SensorSwitch("microphone"),
    }
    push = Pushes()
    store = PrivacyStore(tmp_path / "privacy.json")
    module = PrivacyModule(bus, store, switches, push, "srv", poll_interval=poll)
    return bus, switches, push, store, module


def test_module_loads_saved_state_before_start(tmp_path):
    PrivacyStore(tmp_path / "privacy.json").update({"microphone": False}, "cli")
    _, switches, _, _, module = make_module(tmp_path)
    assert switches["microphone"].enabled is False
    assert switches["camera"].enabled is True
    assert module.snapshot()["microphone"]["by"] == "cli"


def test_module_request_switches_saves_pushes_and_reports(run, tmp_path):
    async def scenario():
        bus, switches, push, store, module = make_module(tmp_path)
        changed = bus.subscribe("privacy.changed")
        await module.start()
        await asyncio.wait_for(changed.get(), 2)  # Stand beim Start
        await module.request("camera", False, "dashboard")
        event = await asyncio.wait_for(changed.get(), 2)
        with pytest.raises(PrivacyError):
            await module.request("camera", "aus", "dashboard")
        await module.stop()
        return event, switches, push, store

    event, switches, push, store = run(scenario())
    assert switches["camera"].enabled is False
    assert store.load()["camera"].by == "dashboard"
    assert event.payload["sensors"]["camera"]["enabled"] is False
    assert ({"camera": False, "microphone": True}, None) in push.calls


def test_module_follows_file_written_by_cli(run, tmp_path):
    async def scenario():
        _, switches, push, store, module = make_module(tmp_path)
        await module.start()
        await asyncio.sleep(0.05)
        # wie ``companion privacy all off`` aus einem anderen Prozess
        PrivacyStore(store.path).update({"camera": False, "microphone": False}, "cli")
        await wait_until(lambda: not switches["microphone"].enabled, 2)
        await module.stop()
        return switches, push

    switches, push = run(scenario())
    assert not switches["camera"].enabled
    assert push.calls[-1] == ({"camera": False, "microphone": False}, None)


def test_module_pushes_state_to_newly_connected_worker(run, tmp_path):
    async def scenario():
        bus, _, push, _, module = make_module(tmp_path)
        await module.start()
        await asyncio.sleep(0.05)
        await bus.publish(Event("srv", "worker.connected", {"node_id": "nord2-02"}))
        await wait_until(lambda: any(n == "nord2-02" for _, n in push.calls), 2)
        await module.stop()

    run(scenario())


def test_module_survives_failing_push(run, tmp_path):
    async def failing(states, node_id):
        raise RuntimeError("Worker weg")

    async def scenario():
        bus = EventBus()
        module = PrivacyModule(
            bus,
            PrivacyStore(tmp_path / "p.json"),
            {"camera": SensorSwitch("camera")},
            failing,
            "srv",
            poll_interval=0.02,
        )
        await module.start()
        await module.request("camera", False, "test")
        await asyncio.sleep(0.05)
        assert not module.task.done()
        await module.stop()

    run(scenario())


# -- Server ↔ Worker über das Netz --------------------------------------------


def test_server_pushes_privacy_set_and_worker_stores_it(run, tmp_path):
    async def scenario():
        stack = Stack()
        port = await stack.start()
        camera = SensorSwitch("camera")
        privacy = WorkerPrivacy(
            PrivacyStore(tmp_path / "worker.json"),
            {"camera": camera, "microphone": SensorSwitch("microphone")},
        )
        reported = []

        async def report():
            reported.append(camera.enabled)

        privacy.reporters["camera"] = report
        worker = make_worker(port, node_id="nord2-02")
        worker.register_handler("privacy.set", privacy.handle)
        job = asyncio.create_task(worker.run())
        await asyncio.wait_for(worker.connected.wait(), 2)
        task = await stack.tasks.assign(
            "nord2-02", "privacy.set", {"sensors": {"camera": False}}
        )
        await wait_until(lambda: task.status == "completed", 2)
        bad = await stack.tasks.assign("nord2-02", "privacy.set", {"sensors": 1})
        await wait_until(lambda: bad.status == "failed", 2)
        worker.stop()
        await job
        await stack.server.stop()
        return task, camera, reported

    task, camera, reported = run(scenario())
    assert task.result == {"applied": {"camera": False, "microphone": True}}
    assert camera.enabled is False
    assert reported == [False]
    # Worker merkt sich den Stand (auch ohne Server, nach Neustart)
    again = SensorSwitch("camera")
    WorkerPrivacy(PrivacyStore(tmp_path / "worker.json"), {"camera": again})
    assert again.enabled is False


def test_assign_to_unknown_worker_fails(run):
    async def scenario():
        stack = Stack()
        with pytest.raises(RuntimeError):
            await stack.tasks.assign("niemand", "privacy.set", {})

    run(scenario())


def test_server_node_pushes_to_connected_workers(run, tmp_path):
    async def scenario():
        config = build_config(
            {"node": {"id": "srv"}, "server": {"host": "127.0.0.1", "port": 0}},
            base_dir=tmp_path,
        )
        node = ServerNode(config, port=0)
        await node.server.start()
        camera = SensorSwitch("camera")
        privacy = WorkerPrivacy(PrivacyStore(tmp_path / "w.json"), {"camera": camera})
        worker = make_worker(node.server.bound_port, node_id="nord2-02")
        worker.register_handler("privacy.set", privacy.handle)
        job = asyncio.create_task(worker.run())
        await asyncio.wait_for(worker.connected.wait(), 2)
        await node.push_privacy({"camera": False, "microphone": True}, None)
        await wait_until(lambda: not camera.enabled, 2)
        worker.stop()
        await job
        await node.server.stop()
        return node

    node = run(scenario())
    assert set(node.snapshot()["privacy"]) == {"camera", "microphone"}


# -- Kamera im Worker ---------------------------------------------------------

STATE_LINE = (
    "import json, sys, time\n"
    "print(json.dumps({'name': 'sensor.state', 'data': {'sensor': 'w/camera',"
    " 'captured_at': '2026-12-13T00:00:00+00:00', 'schema': 1,"
    " 'sensor_type': 'camera', 'enabled': True, 'recording': True}}), flush=True)\n"
    "time.sleep(30)\n"
)


def test_switched_bridge_runs_process_only_while_on(run, tmp_path):
    started = tmp_path / "starts"
    script = f"open({str(started)!r}, 'a').write('x')\n" + STATE_LINE
    command = [sys.executable, "-c", textwrap.dedent(script)]
    sent = []

    async def send(name, data):
        sent.append((name, data))

    async def scenario():
        switch = SensorSwitch("camera", enabled=False)
        bridge = ProcessEventBridge("vision", command, send, stop_timeout=1.0)
        switched = SwitchedBridge(bridge, switch, "w/camera", send)
        job = asyncio.create_task(switched.run())
        await wait_until(lambda: sent, 2)  # Meldung "aus" ohne Prozess
        assert not started.exists()
        switch.set(True)
        await wait_until(lambda: any(d.get("recording") for _, d in sent), 10)
        switch.set(False)
        await wait_until(
            lambda: bridge.process is None and not sent[-1][1]["enabled"], 10
        )
        switched.stop()
        await job
        return bridge

    bridge = run(scenario())
    assert bridge.starts == 1
    assert started.read_text() == "x"
    for name, data in sent:
        parse_sensor_event(name, data)
    assert sent[0][1]["enabled"] is False and sent[-1][1]["recording"] is False


def test_switched_bridge_report_without_connection_is_quiet(run):
    async def offline(name, data):
        raise ConnectionError("weg")

    async def scenario():
        bridge = ProcessEventBridge("vision", ["true"], offline)
        switched = SwitchedBridge(
            bridge, SensorSwitch("camera", False), "w/camera", offline
        )
        await switched.report_off()

    run(scenario())


# -- Mikrofon im Server -------------------------------------------------------

CONFIG = VoiceConfig(enabled=True, level_interval=0.2, transcribe=False)


class TrackingSource(SyntheticAudioSource):
    opened = 0
    released = 0

    def __init__(self):
        super().__init__([(1.0, 30)], realtime=True, name="parec")

    def _open(self):
        TrackingSource.opened += 1

    def release(self):
        self.close()
        TrackingSource.released += 1

    def recover(self):
        self.close()
        self.open()


def test_voice_module_follows_switch(run):
    TrackingSource.opened = TrackingSource.released = 0

    async def scenario():
        bus = EventBus()
        states = bus.subscribe("sensor.state")
        levels = bus.subscribe("audio.level")
        switch = SensorSwitch("microphone", enabled=False)
        module = VoiceModule(
            bus, CONFIG, "n", source_factory=lambda s: TrackingSource(), switch=switch
        )
        await module.start()
        first = await asyncio.wait_for(states.get(), 2)
        await asyncio.sleep(0.3)
        assert levels.empty() and TrackingSource.opened == 0
        switch.set(True)
        on = await asyncio.wait_for(states.get(), 2)
        await asyncio.wait_for(levels.get(), 2)
        switch.set(False)
        off = await asyncio.wait_for(states.get(), 2)
        await module.stop()
        return first, on, off, module

    first, on, off, module = run(scenario())
    assert (first.payload["enabled"], first.payload["recording"]) == (False, False)
    assert (on.payload["enabled"], on.payload["recording"]) == (True, True)
    assert (off.payload["enabled"], off.payload["recording"]) == (False, False)
    assert TrackingSource.opened == 1
    # einmal beim Start (aus), einmal nach dem Ausschalten
    assert TrackingSource.released == 2
    assert module.task.exception() is None


def test_parec_release_unloads_sles_module():
    calls = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout=""):
            self.stdout = stdout

    def fake_run(args, **kwargs):
        calls.append(args[1:])
        if args[1:3] == ["list", "short"]:
            return Result("7\tmodule-sles-source\t\n")
        return Result()

    ParecSource().release(run=fake_run)
    assert ["unload-module", "module-sles-source"] in calls


# -- Kommandozeile ------------------------------------------------------------


def write_config(tmp_path, role="server"):
    path = tmp_path / "config" / "local.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(f'[node]\nid = "t"\nrole = "{role}"\n[logging]\nto_file = false\n')
    return str(path)


def test_cli_privacy_switches_and_shows(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("COMPANION_HOME", raising=False)
    config = write_config(tmp_path)
    assert cli.main(["--config", config, "privacy", "camera", "off"]) == 0
    out = capsys.readouterr().out
    assert "camera      AUS" in out and "übernimmt" in out
    assert cli.main(["--config", config, "privacy"]) == 0
    out = capsys.readouterr().out
    assert "camera      AUS" in out and "microphone  an" in out
    assert cli.main(["--config", config, "privacy", "all", "on"]) == 0
    store = PrivacyStore(tmp_path / "runtime" / "privacy.json")
    assert all(r.enabled for r in store.load().values())


def test_cli_privacy_refuses_on_worker(tmp_path, capsys):
    config = write_config(tmp_path, role="worker")
    assert cli.main(["--config", config, "privacy", "camera", "off"]) == 2
    assert "Server-Knoten" in capsys.readouterr().err
    assert not os.path.exists(tmp_path / "runtime" / "privacy.json")
