"""Tests der Bild-Kette (M1.4) ohne Kamera und ohne MediaPipe."""

from __future__ import annotations

from companion.core.sensor_schema import parse_sensor_event
from companion.perception.pipeline import PipelineConfig, PosePipeline
from companion.perception.schema import Pose
from companion.perception.sources import ReplayFrameSource


class Image:
    shape = (480, 640, 3)


def make_pose(captured_at, index=0):
    points = [{"x": 0.5, "y": 0.5, "z": 0.0, "visibility": 0.9}] * 33
    return Pose(
        sensor="nord2-02/camera",
        captured_at=captured_at,
        person_index=index,
        image_width=640,
        image_height=480,
        landmarks=points,
    )


class FakeClock:
    def __init__(self, step=0.1):
        self.now = 0.0
        self.step = step

    def __call__(self):
        self.now += self.step / 3  # drei Aufrufe je Bild
        return self.now


class FakeDetector:
    name = "fake"

    def __init__(self, persons):
        self.persons = list(persons)  # Personen je Bild
        self.timestamps = []

    def detect(self, rgb, timestamp_ms, captured_at=None):
        self.timestamps.append(timestamp_ms)
        count = self.persons.pop(0) if self.persons else 0
        return [make_pose(captured_at, i) for i in range(count)]

    def close(self):
        pass


def run_pipeline(persons, config=None, clock=None):
    events = []
    source = ReplayFrameSource([Image()] * len(persons))
    detector = FakeDetector(persons)
    pipeline = PosePipeline(
        source,
        detector,
        lambda name, data: events.append((name, data)),
        sensor="nord2-02/camera",
        config=config,
        clock=clock or FakeClock(),
    )
    with source:
        pipeline.run()
    return pipeline, detector, events


def test_presence_on_change_and_pose_every_frame():
    pipeline, detector, events = run_pipeline([0, 0, 1, 1, 0])
    presence = [d["count"] for n, d in events if n == "vision.person"]
    assert presence == [0, 1, 0]
    assert sum(1 for n, _ in events if n == "vision.pose") == 2
    assert pipeline.frames == 5
    assert detector.timestamps == sorted(set(detector.timestamps))
    for name, data in events:
        parse_sensor_event(name, data)


def test_pose_rate_is_limited():
    config = PipelineConfig(max_pose_rate=2.0)  # höchstens alle 0,5 s
    _, _, events = run_pipeline([1] * 20, config=config, clock=FakeClock(0.1))
    poses = sum(1 for n, _ in events if n == "vision.pose")
    assert 3 <= poses <= 5  # 20 Bilder × 0,1 s = 2 s


def test_presence_heartbeat_without_change():
    config = PipelineConfig(presence_interval=1.0)
    _, _, events = run_pipeline([0] * 30, config=config, clock=FakeClock(0.1))
    presence = [d for n, d in events if n == "vision.person"]
    assert 3 <= len(presence) <= 4  # Start + ca. jede Sekunde


def test_two_persons_two_poses():
    _, _, events = run_pipeline([2])
    poses = [d for n, d in events if n == "vision.pose"]
    assert [p["person_index"] for p in poses] == [0, 1]


def test_stop_ends_pipeline():
    source = ReplayFrameSource([Image()], loop=True)
    calls = []

    def emit(name, data):
        calls.append(name)
        if len(calls) > 3:
            pipeline.stop()

    pipeline = PosePipeline(source, FakeDetector([1] * 100), emit, sensor="s")
    with source:
        pipeline.run()
    assert pipeline.stop_event.is_set()
