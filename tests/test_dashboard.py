"""Tests des Dashboards (M1.6): Zustand, Feed vom Server, Konfiguration, App.

Ohne Geräte. Der Dashboard-Prozess ist im Feed-Test ein kleines
Python-Skript, das stdin in eine Datei schreibt. Die FastAPI-Tests laufen nur,
wenn das Extra ``dashboard`` (und httpx) installiert ist.
"""

from __future__ import annotations

import asyncio
import io
import json
import sys
import textwrap

import pytest

from companion.config import ConfigError, build_config
from companion.core.bus import EventBus
from companion.core.events import Event
from companion.dashboard import runner
from companion.dashboard.demo import demo_lines
from companion.dashboard.feed import (
    DashboardModule,
    dashboard_command,
    encode_line,
    event_line,
)
from companion.dashboard.state import DashboardState
from companion.nodes import ServerNode

from .conftest import wait_until


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def landmarks(x=0.5):
    return [{"x": x, "y": 0.5, "z": 0.0, "visibility": 0.9} for _ in range(33)]


def event(name, payload, source="nord2-01"):
    return {"type": "event", "name": name, "source": source, "payload": payload}


# -- Zustand ------------------------------------------------------------------


def test_state_collects_events_and_ages():
    clock = Clock()
    state = DashboardState(transcripts=2, clock=clock)
    assert state.apply({"type": "hello", "node": "nord2-01", "token": "x"})
    assert state.apply(
        {
            "type": "snapshot",
            "workers": {"nord2-02": {"status": "online"}},
            "modules": {"voice": {"status": "running"}},
        }
    )
    assert state.apply(event("audio.level", {"rms_dbfs": -40.04, "peak_dbfs": -30}))
    assert state.apply(event("audio.vad", {"active": True}))
    for text in ("eins", "zwei", "drei"):
        assert state.apply(event("speech.transcript", {"text": text}))
    assert state.apply(
        event("sensor.state", {"sensor": "nord2-01/mic0", "enabled": True,
                               "recording": True, "sensor_type": "microphone"})
    )  # fmt: skip
    assert state.apply(event("worker.connected", {"node_id": "nord2-02"}))
    clock.now += 2.5

    data = state.to_dict()
    assert data["feed"] == {
        "connected": True,
        "node": "nord2-01",
        "age_s": 2.5,
        "lines": 9,
        "invalid": 0,
    }
    assert data["server"]["workers"]["nord2-02"]["status"] == "online"
    assert data["audio"]["level"]["rms_dbfs"] == -40.0
    assert data["audio"]["level"]["age_s"] == 2.5
    assert data["audio"]["vad"]["active"] is True
    assert [t["text"] for t in data["audio"]["transcripts"]] == ["drei", "zwei"]
    assert data["sensors"]["nord2-01/mic0"]["recording"] is True
    assert data["notices"][0]["name"] == "worker.connected"
    json.dumps(data)  # muss serialisierbar sein


def test_state_pose_rate_and_person_reset():
    clock = Clock()
    state = DashboardState(clock=clock)
    pose = {"person_index": 0, "image_width": 640, "image_height": 480}
    for _ in range(9):
        state.apply(event("vision.pose", {**pose, "landmarks": landmarks()}))
        clock.now += 0.125
    # zweite Person wird nicht gezeichnet
    state.apply(event("vision.pose", {**pose, "person_index": 1,
                                      "landmarks": landmarks(0.1)}))  # fmt: skip
    data = state.to_dict()["vision"]
    assert data["pose"]["landmarks"][0] == [0.5, 0.5, 0.9]
    assert data["pose_rate"] == pytest.approx(7.1, abs=0.1)

    clock.now += 10
    assert state.to_dict()["vision"]["pose_rate"] == 0.0
    state.apply(event("vision.person", {"count": 0}))
    assert state.to_dict()["vision"]["pose"] is None


@pytest.mark.parametrize(
    "message",
    [
        {"type": "unbekannt"},
        {"name": "x"},
        event("audio.level", {"rms_dbfs": -40}),  # peak fehlt
        event("vision.pose", {"landmarks": [{"x": 1}]}),
        {"type": "snapshot", "workers": []},
        "keine zeile",
    ],
)
def test_state_rejects_invalid_lines(message):
    state = DashboardState()
    version = state.version
    assert not state.apply(message)
    assert state.invalid == 1
    assert state.version == version


def test_state_ignores_unknown_events_without_counting_them_invalid():
    state = DashboardState()
    assert not state.apply(event("system.heartbeat", {"status": "alive"}))
    assert state.invalid == 0


def test_demo_lines_are_valid_for_state():
    state = DashboardState()
    lines = demo_lines()
    for _ in range(200):
        _, line = next(lines)
        state.apply(json.loads(encode_line(line)))
    assert state.invalid == 0
    data = state.to_dict()
    assert data["vision"]["pose"] and data["audio"]["transcripts"]


# -- Feed (Server-Seite) ------------------------------------------------------


def test_event_line_drops_world_landmarks():
    ev = Event(
        source="nord2-02",
        name="vision.pose",
        payload={"landmarks": [1], "world_landmarks": [2]},
    )
    line = event_line(ev)
    assert line["payload"] == {"landmarks": [1]}
    assert ev.payload["world_landmarks"] == [2]  # Original unverändert


def test_dashboard_command_with_and_without_launcher():
    direct = dashboard_command("", "/usr/bin/python3", "0.0.0.0", 8000, 20)
    assert direct[:4] == [
        "/usr/bin/python3",
        "-m",
        "companion.dashboard",
        "--stdin-feed",
    ]
    assert "8000" in direct
    proot = dashboard_command(
        "proot-distro login debian --", "~/.venvs/c/bin/python", "0.0.0.0", 8000, 5
    )
    assert proot[:4] == ["proot-distro", "login", "debian", "--"]
    assert proot[4:6] == ["sh", "-c"]
    assert proot[6].startswith("exec ~/.venvs/c/bin/python -m companion.dashboard")
    assert "--transcripts 5" in proot[6]


def recorder(path) -> list[str]:
    script = f"""
        import sys
        with open({str(path)!r}, "a") as out:
            for line in sys.stdin:
                out.write(line)
                out.flush()
    """
    return [sys.executable, "-c", textwrap.dedent(script)]


def read_lines(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_module_feeds_process_and_stops_it(run, tmp_path):
    out = tmp_path / "feed.jsonl"

    async def scenario():
        bus = EventBus()
        module = DashboardModule(
            bus,
            recorder(out),
            lambda: {"node": "n1", "workers": {}, "modules": {}},
            "n1",
            token="geheim",
            snapshot_interval=0.1,
        )
        await module.start()
        await wait_until(lambda: len(read_lines(out)) >= 2)
        await bus.publish(
            Event(source="n2", name="vision.person", payload={"count": 1})
        )
        await wait_until(
            lambda: any(line.get("name") == "vision.person" for line in read_lines(out))
        )
        await wait_until(
            lambda: sum(line["type"] == "snapshot" for line in read_lines(out)) >= 3
        )
        await module.stop()
        return module

    module = run(scenario())
    lines = read_lines(out)
    assert lines[0]["type"] == "hello"
    assert lines[0]["token"] == "geheim"
    assert lines[1]["type"] == "snapshot"
    assert module.bridge.process is None
    assert module.bus.subscriber_count("*") == 0  # Abo endet mit dem Prozess


def test_module_restarts_dashboard_process(run, tmp_path):
    out = tmp_path / "feed.jsonl"
    # liest nur hello und endet dann
    script = f"""
        import sys
        with open({str(out)!r}, "a") as f:
            f.write(sys.stdin.readline())
    """
    command = [sys.executable, "-c", textwrap.dedent(script)]

    async def scenario():
        module = DashboardModule(
            EventBus(), command, dict, "n1", min_delay=0.05, max_delay=0.1
        )
        await module.start()
        await wait_until(lambda: len(read_lines(out)) >= 2)
        await module.stop()
        return module

    module = run(scenario())
    assert module.bridge.starts >= 2
    assert all(line["type"] == "hello" for line in read_lines(out))


def test_server_node_registers_dashboard_only_when_enabled():
    off = ServerNode(build_config({"node": {"id": "s"}}))
    assert "dashboard" not in off.core.status_snapshot()
    node = ServerNode(
        build_config({"node": {"id": "s"}, "dashboard": {"enabled": True}})
    )
    assert "dashboard" in node.core.status_snapshot()
    snapshot = node.snapshot()
    assert snapshot["node"] == "s"
    assert set(snapshot) == {
        "node",
        "workers",
        "modules",
        "bus_dropped",
        "privacy",
        "clock",
        "fusion",
    }


# -- Konfiguration ------------------------------------------------------------


def test_dashboard_config_defaults_and_env_token():
    config = build_config({}, env={"COMPANION_DASHBOARD_TOKEN": "abc"})
    assert config.dashboard.enabled is False
    assert config.dashboard.port == 8000
    assert config.dashboard.token == "abc"


@pytest.mark.parametrize(
    "raw",
    [
        {"port": 0},
        {"host": " "},
        {"transcripts": 0},
        {"snapshot_interval": 0},
        {"restart_min_delay": 5, "restart_max_delay": 1},
        {"enabled": True, "python": ""},
        {"unbekannt": 1},
    ],
)
def test_dashboard_config_rejects_invalid(raw):
    with pytest.raises(ConfigError):
        build_config({"dashboard": raw})


# -- Prozess ------------------------------------------------------------------


def test_read_hello_accepts_only_hello():
    hello = {"type": "hello", "token": "t"}
    assert runner.read_hello(io.BytesIO(encode_line(hello)), 1) == hello
    assert runner.read_hello(io.BytesIO(b'{"type": "event"}\n'), 1) is None
    assert runner.read_hello(io.BytesIO(b"kaputt\n"), 1) is None
    assert runner.read_hello(io.BytesIO(b""), 1) is None


def test_stdin_reader_applies_lines_and_reports_eof(run):
    lines = encode_line(event("vision.person", {"count": 2})) + b"kaputt\n"

    async def scenario():
        state = DashboardState()
        state.set_connected(True)
        ended = asyncio.Event()
        runner.start_stdin_reader(
            io.BytesIO(lines), state, asyncio.get_running_loop(), ended.set
        )
        await asyncio.wait_for(ended.wait(), 5)
        await asyncio.sleep(0)
        return state

    state = run(scenario())
    assert state.persons["count"] == 2
    assert state.invalid == 1
    assert state.feed_connected is False


def test_runner_rejects_bad_arguments():
    assert runner.main(["--demo", "--port", "0"]) == runner.EXIT_SETUP
    with pytest.raises(SystemExit):
        runner.main([])  # Betriebsart fehlt


# -- FastAPI ------------------------------------------------------------------


@pytest.fixture
def client_for():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from companion.dashboard.app import create_app

    def make(state, token="", on_request=None):
        return TestClient(create_app(state, token=token, on_request=on_request))

    return make


def test_app_serves_page_state_and_health(client_for):
    state = DashboardState()
    state.apply({"type": "hello", "node": "nord2-01"})
    client = client_for(state)
    assert client.get("/healthz").json() == {"ok": True, "feed_connected": True}
    page = client.get("/")
    assert page.status_code == 200 and "Companion" in page.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/api/state").json()["feed"]["node"] == "nord2-01"


def test_app_requires_token_when_configured(client_for):
    client = client_for(DashboardState(), token="geheim")
    assert client.get("/healthz").status_code == 200
    assert client.get("/").status_code == 401
    assert client.get("/api/state?token=falsch").status_code == 401
    assert client.get("/?token=geheim").status_code == 200
    # Cookie aus dem ersten Aufruf reicht danach
    assert client.get("/api/state").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_state_events_stream_on_change(run):
    pytest.importorskip("fastapi")
    from companion.dashboard.app import state_events

    async def scenario():
        state = DashboardState()
        polls = 0

        async def disconnected():
            nonlocal polls
            polls += 1
            if polls == 3:
                state.apply(event("vision.person", {"count": 1}))
            return polls > 6

        return [
            chunk
            async for chunk in state_events(state, disconnected, interval=0.01, idle=10)
        ]

    chunks = run(scenario())
    # erster Zustand und genau eine Änderung, sonst nichts (idle = 10 s)
    assert len(chunks) == 2
    assert all(c.startswith("data: ") and c.endswith("\n\n") for c in chunks)
    assert json.loads(chunks[1][6:])["vision"]["persons"]["count"] == 1


# -- Datenschutz-Schalter (M1.7) ----------------------------------------------


def test_app_switch_needs_token(client_for):
    calls = []
    client = client_for(DashboardState(), on_request=lambda *a: calls.append(a))
    response = client.post("/api/privacy", json={"sensor": "camera", "enabled": False})
    assert response.status_code == 403
    assert calls == []


def test_app_switch_with_token(client_for):
    calls = []
    client = client_for(
        DashboardState(), token="geheim", on_request=lambda *a: calls.append(a)
    )
    body = {"sensor": "camera", "enabled": False}
    assert client.post("/api/privacy", json=body).status_code == 401
    ok = client.post("/api/privacy?token=geheim", json=body)
    assert ok.status_code == 202
    assert calls == [("camera", False)]
    # Cookie reicht; ungültige Eingaben werden abgewiesen
    assert (
        client.post("/api/privacy", json={"sensor": "x", "enabled": 1}).status_code
        == 400
    )
    assert (
        client.post(
            "/api/privacy",
            content="sensor=camera",
            headers={"content-type": "text/plain"},
        ).status_code
        == 415
    )
    assert calls == [("camera", False)]


def test_state_tracks_privacy_and_controls():
    state = DashboardState()
    state.apply({"type": "hello", "node": "n", "controls": True})
    state.apply(
        {
            "type": "snapshot",
            "workers": {},
            "modules": {},
            "privacy": {"camera": {"enabled": True, "by": "start"}},
        }
    )
    assert state.to_dict()["controls"] is True
    assert state.to_dict()["privacy"]["camera"]["enabled"] is True
    assert state.apply(
        {
            "type": "event",
            "name": "privacy.changed",
            "source": "n",
            "payload": {"sensors": {"camera": {"enabled": False, "by": "cli"}}},
        }
    )
    view = state.to_dict()
    assert view["privacy"]["camera"] == {
        "enabled": False,
        "changed_at": None,
        "by": "cli",
    }
    assert view["notices"][0]["name"] == "privacy.changed"


def test_demo_requester_switches_state():
    from companion.dashboard.runner import demo_requester

    state = DashboardState()
    lines = demo_lines(controls=True)
    for _ in range(3):
        state.apply(next(lines)[1])
    assert state.controls is True
    demo_requester(state)("camera", False)
    view = state.to_dict()
    assert view["privacy"]["camera"]["enabled"] is False
    camera = [s for s in view["sensors"].values() if s["sensor_type"] == "camera"]
    assert camera and not camera[0]["recording"]


def test_stdout_requester_writes_bridge_line():
    from companion.dashboard.runner import stdout_requester

    out = io.StringIO()
    stdout_requester(out)("microphone", True)
    line = json.loads(out.getvalue())
    assert line == {
        "name": "privacy.request",
        "data": {"sensor": "microphone", "enabled": True},
    }


def _module(token, on_request):
    return DashboardModule(
        EventBus(), ["true"], dict, "n", token=token, on_request=on_request
    )


def test_feed_module_accepts_requests_only_with_token(run):
    calls = []

    async def request(sensor, enabled, by):
        if sensor not in ("camera", "microphone"):
            raise ValueError("unbekannt")
        calls.append((sensor, enabled, by))

    async def scenario():
        open_module = _module("", request)
        assert open_module.hello()["controls"] is False
        await open_module.handle_line(
            "privacy.request", {"sensor": "camera", "enabled": False}
        )
        guarded = _module("geheim", request)
        assert guarded.hello()["controls"] is True
        await guarded.handle_line("vision.pose", {})
        await guarded.handle_line("privacy.request", {"sensor": "x", "enabled": False})
        await guarded.handle_line(
            "privacy.request", {"sensor": "camera", "enabled": False}
        )
        return guarded

    guarded = run(scenario())
    assert calls == [("camera", False, "dashboard")]
    assert guarded.requests == 1
