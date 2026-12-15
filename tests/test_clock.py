"""Uhrzeitabgleich (M1b.1): Messung, Schätzung, Prüfung, Protokoll."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from companion.core.bus import EventBus
from companion.core.clock import (
    ClockError,
    ClockEstimator,
    ClockMonitor,
    ClockSample,
    clock_sample,
    parse_time,
    to_server_time,
)
from companion.core.registry import WorkerRegistry
from companion.device.protocol import Message, MessageType
from companion.device.server import WorkerServer

from .conftest import wait_until
from .test_network import make_worker

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def s(seconds):
    return T0 + timedelta(seconds=seconds)


def test_sample_symmetric_delay_finds_offset():
    # Worker-Uhr 2 s vor; je 50 ms Laufzeit hin und zurück, 10 ms Bearbeitung.
    offset = 2.0
    t0 = s(0 + offset)
    t1 = s(0.05)
    t2 = s(0.06)
    t3 = s(0.11 + offset)
    sample = clock_sample(t0, t1, t2, t3)
    assert sample.offset_s == pytest.approx(2.0)
    assert sample.rtt_s == pytest.approx(0.1)


def test_sample_asymmetric_delay_error_within_half_rtt():
    t0, t1, t2, t3 = s(0), s(0.09), s(0.09), s(0.1)
    sample = clock_sample(t0, t1, t2, t3)
    assert abs(sample.offset_s) <= sample.rtt_s / 2 + 1e-9


def test_estimator_uses_shortest_round_trip():
    estimator = ClockEstimator(window=3)
    assert estimator.best() is None and estimator.report() is None
    estimator.add(ClockSample(0.5, 0.4))
    estimator.add(ClockSample(0.01, 0.02))
    estimator.add(ClockSample(0.3, 0.3))
    assert estimator.best() == ClockSample(0.01, 0.02)
    estimator.add(ClockSample(0.2, 0.2))
    estimator.add(ClockSample(0.2, 0.2))
    estimator.add(ClockSample(0.1, 0.1))  # gute Probe aus dem Fenster gefallen
    assert estimator.report() == {"offset_s": 0.1, "rtt_s": 0.1, "samples": 3}
    with pytest.raises(ValueError):
        ClockEstimator(window=0)


def test_monitor_reports_only_state_changes(caplog):
    monitor = ClockMonitor(0.1)
    assert monitor.update("w", {"offset_s": 0.01, "rtt_s": 0.02}) is True
    assert monitor.update("w", {"offset_s": 0.02, "rtt_s": 0.02}) is False
    with caplog.at_level("WARNING"):
        assert monitor.update("w", {"offset_s": -0.5, "rtt_s": 0.02}) is True
    assert "weicht um -0.500 s ab" in caplog.text
    assert monitor.update("w", {"offset_s": -0.6}) is False
    assert monitor.update("w", {"offset_s": 0.0}) is True
    assert monitor.offset("w") == 0.0
    assert monitor.snapshot()["w"]["ok"] is True
    monitor.forget("w")
    assert monitor.offset("w") is None
    with pytest.raises(ClockError):
        monitor.update("w", {"offset_s": "x"})
    with pytest.raises(ValueError):
        ClockMonitor(0)


def test_time_helpers():
    assert to_server_time("2026-12-15T12:00:02+00:00", 2.0) == T0.isoformat()
    with pytest.raises(ClockError):
        parse_time("2026-12-15T12:00:00")
    with pytest.raises(ClockError):
        parse_time("gestern")
    with pytest.raises(ClockError):
        parse_time(5)


def test_worker_measures_and_server_checks_offset(run):
    async def scenario():
        bus = EventBus()
        events = bus.subscribe("clock.offset")
        monitor = ClockMonitor(0.1)
        server = WorkerServer(
            WorkerRegistry(), bus=bus, host="127.0.0.1", port=0, clock=monitor
        )
        await server.start()
        worker = make_worker(server.bound_port)
        job = asyncio.create_task(worker.run())
        await wait_until(lambda: "w1" in monitor.states)
        event = await asyncio.wait_for(events.get(), 2)
        assert event.payload["node_id"] == "w1"
        assert event.payload["ok"] is True
        assert event.payload["max_offset_s"] == 0.1
        # Gleiche Uhr auf beiden Seiten: Versatz nahe 0.
        assert abs(monitor.offset("w1")) < 0.05
        assert worker.clock.report()["samples"] >= 1
        worker.stop()
        await job
        await wait_until(lambda: "w1" not in monitor.states)
        await server.stop()

    run(scenario())


def test_worker_ignores_ack_without_received_at():
    worker = make_worker(1)
    worker._pending_heartbeats["h1"] = T0.isoformat()
    worker._handle_heartbeat_ack(
        Message(type=MessageType.HEARTBEAT_ACK, source="core", payload={"ack": "h1"})
    )
    assert worker.clock.best() is None
    worker._pending_heartbeats["h2"] = T0.isoformat()
    worker._handle_heartbeat_ack(
        Message(
            type=MessageType.HEARTBEAT_ACK,
            source="core",
            payload={"ack": "h2", "received_at": "kaputt"},
        )
    )
    assert worker.clock.best() is None
