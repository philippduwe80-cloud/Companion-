"""Tests des Bild-Dienstes als Prozess (M1.4): Runner, Brücke, Weiterleitung.

Ohne Kamera und ohne MediaPipe: Der Teilprozess ist ein kleines
Python-Skript, die Erkennung ein Fake.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

from companion.config import ConfigError, build_config
from companion.core.sensor_schema import parse_sensor_event
from companion.device.bridge import ProcessEventBridge
from companion.nodes import build_vision_bridge, vision_command
from companion.perception import runner
from companion.perception.schema import PersonPresence
from companion.perception.sources import ReplayFrameSource

from .conftest import wait_until
from .test_network import Stack, make_worker
from .test_pose_pipeline import FakeDetector, Image

PRESENCE = PersonPresence(
    sensor="w1/camera", captured_at="2026-12-12T10:00:00+00:00", count=1
).to_data()


def child(script: str) -> list[str]:
    return [sys.executable, "-c", textwrap.dedent(script)]


def emitting(lines: list[str], then: str = "") -> list[str]:
    body = "".join(f"print({line!r}, flush=True)\n" for line in lines)
    return child("import sys, time\n" + body + then)


class Collector:
    def __init__(self, fail: bool = False):
        self.events = []
        self.fail = fail

    async def __call__(self, name, data):
        if self.fail:
            raise ConnectionError("nicht verbunden")
        self.events.append((name, data))


# -- Brücke -------------------------------------------------------------------


def test_bridge_forwards_valid_lines_and_logs_stderr(run, caplog):
    caplog.set_level("INFO", logger="companion.device.bridge")
    lines = [
        json.dumps({"name": "vision.person", "data": PRESENCE}),
        "kein json",
        json.dumps({"name": "x", "data": [1]}),
        json.dumps({"name": "vision.person", "data": {**PRESENCE, "count": 0}}),
    ]
    command = emitting(
        lines,
        then="print('WARNING companion.x: meldung', file=sys.stderr, flush=True)\n"
        "print('fremd', file=sys.stderr, flush=True)\ntime.sleep(30)\n",
    )

    async def scenario():
        sink = Collector()
        bridge = ProcessEventBridge("vision", command, sink)
        job = asyncio.create_task(bridge.run())
        await wait_until(lambda: len(sink.events) == 2 and bridge.invalid == 2)
        await wait_until(lambda: "vision| companion.x: meldung" in caplog.text)
        bridge.stop()
        await job
        return sink, bridge

    sink, bridge = run(scenario())
    assert [data["count"] for _, data in sink.events] == [1, 0]
    assert bridge.forwarded == 2
    assert bridge.starts == 1
    assert bridge.process is None
    assert "vision| fremd" not in caplog.text  # nur DEBUG


def test_bridge_reports_tail_after_failure(run, caplog):
    caplog.set_level("INFO", logger="companion.device.bridge")
    command = child("import sys; print('Traceback xyz', file=sys.stderr); sys.exit(1)")

    async def scenario():
        bridge = ProcessEventBridge("vision", command, Collector(), min_delay=1)
        job = asyncio.create_task(bridge.run())
        await wait_until(lambda: "letzte Ausgaben" in caplog.text)
        bridge.stop()
        await job

    run(scenario())
    assert "Traceback xyz" in caplog.text


def test_bridge_drops_events_without_connection(run):
    line = json.dumps({"name": "vision.person", "data": PRESENCE})

    async def scenario():
        bridge = ProcessEventBridge(
            "vision", emitting([line] * 3, then="time.sleep(30)\n"), Collector(True)
        )
        job = asyncio.create_task(bridge.run())
        await wait_until(lambda: bridge.dropped == 3)
        bridge.stop()
        await job
        return bridge

    bridge = run(scenario())
    assert bridge.forwarded == 0


def test_bridge_restarts_ended_process_with_backoff(run, caplog):
    caplog.set_level("WARNING", logger="companion.device.bridge")
    line = json.dumps({"name": "vision.person", "data": PRESENCE})

    async def scenario():
        sink = Collector()
        bridge = ProcessEventBridge(
            "vision", emitting([line]), sink, min_delay=0.05, max_delay=0.1
        )
        job = asyncio.create_task(bridge.run())
        await wait_until(lambda: bridge.starts >= 3 and len(sink.events) >= 3)
        bridge.stop()
        await job
        return bridge

    run(scenario())
    # Der letzte Lauf kann beim Stopp beendet worden sein; frühere endeten selbst.
    assert "Prozess beendet (Code 0)" in caplog.text


def test_bridge_stop_ends_whole_process_group(run, tmp_path):
    # Der Kindprozess startet einen Enkel (wie proot); beide müssen enden.
    pid_file = tmp_path / "grandchild.pid"
    script = f"""
        import subprocess, sys, time
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        open({str(pid_file)!r}, "w").write(str(p.pid))
        print("bereit", file=sys.stderr, flush=True)
        time.sleep(60)
    """

    async def scenario():
        bridge = ProcessEventBridge("vision", child(script), Collector())
        job = asyncio.create_task(bridge.run())
        await wait_until(lambda: pid_file.exists() and pid_file.read_text())
        bridge.stop()
        await asyncio.wait_for(job, 10)
        return int(pid_file.read_text())

    grandchild = run(scenario())

    def gone():
        try:
            os.kill(grandchild, 0)
        except ProcessLookupError:
            return True
        # Zombie (noch nicht abgeholt) zählt als beendet.
        try:
            with open(f"/proc/{grandchild}/stat") as handle:
                return handle.read().split(")")[-1].split()[0] == "Z"
        except OSError:
            return True

    async def check():
        await wait_until(gone, timeout=5)

    run(check())


def test_bridge_start_failure_retries(run):
    async def scenario():
        bridge = ProcessEventBridge(
            "vision", ["/gibt/es/nicht"], Collector(), min_delay=0.02, max_delay=0.05
        )
        job = asyncio.create_task(bridge.run())
        await wait_until(lambda: bridge.starts >= 2)
        bridge.stop()
        await job

    run(scenario())


# -- Runner -------------------------------------------------------------------


def runner_args(**overrides):
    args = runner.build_parser().parse_args(
        ["--model", "x.task", "--sensor", "w1/camera", "--stats-interval", "999"]
    )
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


def parse_lines(text):
    return [json.loads(line) for line in text.splitlines()]


def test_runner_writes_schema_valid_json_lines():
    out = io.StringIO()
    persons = [1, 1, 0]
    code = runner.run(
        runner_args(),
        out,
        detector=FakeDetector(persons),
        source=ReplayFrameSource([Image()] * len(persons)),
    )
    messages = parse_lines(out.getvalue())
    names = [m["name"] for m in messages]
    # Quelle zu Ende ohne Stopp = Fehler, damit die Brücke neu startet.
    assert code == runner.EXIT_SOURCE
    assert names[0] == names[-1] == "sensor.state"
    assert messages[0]["data"]["recording"] is True
    assert messages[-1]["data"]["recording"] is False
    assert names.count("vision.pose") == 2
    assert names.count("vision.person") == 2  # 1 → 0
    for message in messages:
        parse_sensor_event(message["name"], message["data"])


def test_runner_stops_when_stdin_closes():
    out = io.StringIO()

    class Slow(ReplayFrameSource):
        def _read(self):
            time.sleep(0.01)
            return super()._read()

    code = runner.run(
        runner_args(),
        out,
        stdin=io.StringIO(""),
        detector=FakeDetector([]),
        source=Slow([Image()], loop=True),
    )
    assert code == runner.EXIT_OK
    assert parse_lines(out.getvalue())[-1]["data"]["recording"] is False


def test_runner_ends_quietly_when_stdout_is_gone():
    class Closed(io.StringIO):
        def write(self, text):
            raise BrokenPipeError

    code = runner.run(
        runner_args(),
        Closed(),
        detector=FakeDetector([1]),
        source=ReplayFrameSource([Image()]),
    )
    assert code == runner.EXIT_OK


def test_runner_reports_missing_mediapipe_or_model(tmp_path):
    code = runner.run(
        runner_args(model=str(tmp_path / "fehlt.task")),
        io.StringIO(),
        source=ReplayFrameSource([Image()]),
    )
    assert code == runner.EXIT_SETUP


# -- Konfiguration und Befehl --------------------------------------------------


def config(**vision):
    return build_config(
        {"node": {"id": "nord2-02", "role": "worker"}, "vision": vision},
        base_dir=Path("/data/home/Companion"),
    )


def test_vision_command_with_proot_launcher():
    command = vision_command(config(enabled=True))
    assert command[:4] == ["proot-distro", "login", "debian", "--"]
    assert command[4:6] == ["sh", "-c"]
    script = command[6]
    assert script.startswith("exec ~/.venvs/companion/bin/python -m ")
    assert "companion.perception --watch-stdin" in script
    assert "/data/home/Companion/runtime/models/pose_landmarker_lite.task" in script
    assert "--sensor nord2-02/camera" in script
    assert "http://127.0.0.1:8080/video" in script


def test_vision_command_without_launcher_quotes_nothing_in_shell():
    command = vision_command(
        config(launcher="", python="/usr/bin/python3", source="a b")
    )
    assert command[:3] == ["/usr/bin/python3", "-m", "companion.perception"]
    assert command[command.index("--source") + 1] == "a b"


def test_vision_config_validation():
    for bad in (
        {"width": 10},
        {"num_poses": 0},
        {"max_pose_rate": -1},
        {"restart_min_delay": 5, "restart_max_delay": 1},
        {"enabled": True, "python": " "},
    ):
        try:
            config(**bad)
        except ConfigError:
            continue
        raise AssertionError(f"nicht abgelehnt: {bad}")


# -- Ende zu Ende: Teilprozess → Worker → Server → Bus -------------------------


def test_events_reach_server_bus(run):
    lines = [json.dumps({"name": "vision.person", "data": PRESENCE})] * 20
    command = emitting(lines, then="time.sleep(30)\n")

    async def scenario():
        stack = Stack()
        port = await stack.start()
        worker = make_worker(port)
        bridge = ProcessEventBridge("vision", command, worker.send_event)
        jobs = [asyncio.create_task(worker.run())]
        await asyncio.wait_for(worker.connected.wait(), 2)
        jobs.append(asyncio.create_task(bridge.run()))
        seen = []
        await wait_until(
            lambda: seen.extend(stack.event_names()) or "vision.person" in seen
        )
        bridge.stop()
        worker.stop()
        await asyncio.gather(*jobs)
        await stack.server.stop()
        return bridge

    bridge = run(scenario())
    assert bridge.forwarded + bridge.dropped == 20


def test_build_vision_bridge_uses_agent_send_event():
    agent = SimpleNamespace(send_event=object())
    bridge = build_vision_bridge(config(enabled=True), agent)
    assert bridge.send is agent.send_event
    assert bridge.command[0] == "proot-distro"
