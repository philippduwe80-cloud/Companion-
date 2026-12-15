"""RGB-D-Mock (M1b.1): synchrone Bilder, Tiefe → Raumkoordinaten ohne Hardware."""

import io
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from companion.config import build_config
from companion.nodes import send_camera_info, vision_command
from companion.perception import runner
from companion.perception.depth import person_position, sample_depth, with_depth
from companion.perception.pipeline import PipelineConfig, PosePipeline
from companion.perception.schema import POSE_LANDMARK_NAMES
from companion.spatial.transform import CameraTransform

numpy = pytest.importorskip("numpy")

from companion.perception.rgbd import (  # noqa: E402
    DEFAULT_MOCK_POSE,
    MockPoseDetector,
    MockRgbdSource,
    MockScene,
)

START = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def open_mock(**kw):
    kw.setdefault("start", START)
    source = MockRgbdSource(**kw)
    source.open()
    return source


def test_frames_are_synchronous_with_intrinsics():
    source = open_mock(fps=10, max_frames=3)
    frames = list(source.frames())
    assert len(frames) == 3
    first = frames[0]
    assert first.rgb.shape == (424, 512, 3) and first.rgb.dtype == numpy.uint8
    assert first.depth.shape == (424, 512) and first.depth.dtype == numpy.uint16
    assert first.intrinsics.width == 512
    assert first.captured_at == START
    assert frames[2].captured_at.timestamp() - START.timestamp() == pytest.approx(0.2)
    valid = first.depth[first.depth > 0]
    assert valid.min() >= 500 and valid.max() <= 4500


def test_depth_matches_floor_geometry():
    # Kamera 1,8 m hoch, 15° nach unten: Bildmitte trifft den Boden in
    # 1,8 / sin(15°) ≈ 6,95 m – außerhalb des Raums (5 m), also Wand.
    # Mit 45° Neigung trifft die Mitte den Boden nach 1,8 / sin(45°) ≈ 2,55 m.
    pose = CameraTransform("m", (0.1, 2.0, 1.8), (0, 45, 0))
    scene = MockScene(person_from=(4.5, 0.5), period_s=0)
    source = open_mock(transform=pose, scene=scene)
    frame = source.read()
    k = frame.intrinsics
    center = frame.depth_m(round(k.cx), round(k.cy))
    assert center == pytest.approx(1.8 / math.sin(math.radians(45)), abs=0.002)
    point = pose.to_room(k.pixel_to_point(k.cx, k.cy, center))
    assert point[2] == pytest.approx(0.0, abs=0.002)


def test_mock_person_ends_up_at_true_room_position():
    source = open_mock(fps=5)
    detector = MockPoseDetector(source, "w/kinect0", "kinect0")
    for _ in range(30):  # 6 s Weg
        frame = source.read()
        poses = detector.detect(frame.rgb, 0, frame.captured_at.isoformat())
        assert len(poses) == 1
        pose = with_depth(poses[0], frame.depth, frame.intrinsics)
        assert pose.position_status == "observed" and pose.camera == "kinect0"
        room = source.transform.to_room(pose.position)
        px, py = source.person_at(frame.index)
        # Gemessen wird die Körpervorderseite: Abstand zur Achse ≈ Radius.
        assert math.hypot(room[0] - px, room[1] - py) == pytest.approx(
            source.scene.person_radius, abs=0.05
        )
        assert room[2] == pytest.approx(0.53 * source.scene.person_height, abs=0.05)


def test_person_outside_view_gives_no_pose():
    behind = MockScene(person_from=(0.05, 0.3), period_s=0)
    source = open_mock(scene=behind)
    frame = source.read()
    detector = MockPoseDetector(source, "w/k")
    assert detector.detect(frame.rgb, 0) == []


def test_camera_outside_room_rejected():
    from companion.perception.sources import SourceError

    with pytest.raises(SourceError, match="nicht im Raum"):
        MockRgbdSource(CameraTransform("m", (9, 1, 1)))
    with pytest.raises(SourceError):
        MockRgbdSource(fps=0)


def test_sample_depth_ignores_invalid_pixels():
    depth = [[0, 0, 0], [0, 2000, 3000], [0, 0, 0]]
    assert sample_depth(depth, 1, 1, window=3) == 2.5
    assert sample_depth([[0]], 0, 0) is None


def test_person_position_none_without_depth():
    source = open_mock(scene=MockScene(period_s=0))
    frame = source.read()
    pose = MockPoseDetector(source, "w/k").detect(frame.rgb, 0)[0]
    empty = numpy.zeros_like(frame.depth)
    assert person_position(pose, empty, frame.intrinsics) is None
    assert with_depth(pose, empty, frame.intrinsics).position is None


def test_pipeline_adds_camera_and_position():
    source = open_mock(max_frames=4)
    events = []
    pipeline = PosePipeline(
        source,
        MockPoseDetector(source, "w/kinect0"),
        lambda name, data: events.append((name, data)),
        "w/kinect0",
        PipelineConfig(stats_interval=999),
        camera="kinect0",
    )
    pipeline.run()
    poses = [data for name, data in events if name == "vision.pose"]
    presence = [data for name, data in events if name == "vision.person"]
    assert len(poses) == 4
    assert all(p["camera"] == "kinect0" for p in poses)
    assert all(p["position_status"] == "observed" for p in poses)
    assert presence[0]["camera"] == "kinect0" and presence[0]["count"] == 1


def test_runner_with_mock_source():
    args = runner.build_parser().parse_args(
        [
            "--source",
            "mock-rgbd",
            "--model",
            "fehlt.task",
            "--sensor",
            "w/kinect0",
            "--camera",
            "kinect0",
            "--camera-pose",
            "0.1,2,1.8,0,15,0",
            "--stats-interval",
            "999",
        ]
    )
    source, detector = runner.open_source_and_detector(args)
    assert isinstance(source, MockRgbdSource) and source.realtime
    assert source.transform.position == (0.1, 2.0, 1.8)
    assert isinstance(detector, MockPoseDetector)
    # Ablauf ohne Echtzeit mit begrenzter Bildzahl.
    quick = MockRgbdSource(source.transform, max_frames=2)
    out = io.StringIO()
    code = runner.run(
        args, out, detector=MockPoseDetector(quick, "w/kinect0"), source=quick
    )
    assert code == runner.EXIT_SOURCE  # Quelle zu Ende
    names = [json.loads(line)["name"] for line in out.getvalue().splitlines()]
    assert names[0] == "sensor.state" and "vision.pose" in names
    with pytest.raises(ValueError):
        runner.parse_camera_pose("1,2,3")
    assert runner.parse_camera_pose(None) is None


def test_default_mock_pose_and_landmark_names():
    assert DEFAULT_MOCK_POSE.position == (0.1, 2.0, 1.8)
    assert len(POSE_LANDMARK_NAMES) == 33


# -- Worker: Befehl je Kamera und camera.info ----------------------------------


def worker_config(**extra):
    raw = {
        "node": {"id": "tower", "role": "worker"},
        "vision": {"enabled": True, "launcher": "", "python": "python3"},
        "cameras": [
            {
                "id": "kinect0",
                "kind": "rgbd",
                "source": "mock-rgbd",
                "position": [0.1, 2.0, 1.8],
                "orientation": [0, 15, 0],
            },
            {"id": "nord", "role": "sub", "source": "http://x/video"},
        ],
    }
    raw.update(extra)
    return build_config(raw, env={}, base_dir=Path("/srv/companion"))


def test_vision_command_per_camera():
    config = worker_config()
    main, sub = config.cameras
    command = vision_command(config, main)
    assert command[command.index("--sensor") + 1] == "tower/kinect0"
    assert command[command.index("--camera") + 1] == "kinect0"
    assert command[command.index("--source") + 1] == "mock-rgbd"
    assert command[command.index("--camera-pose") + 1] == "0.1,2,1.8,0,15,0"
    other = vision_command(config, sub)
    assert other[other.index("--source") + 1] == "http://x/video"
    assert "--camera-pose" not in other


def test_send_camera_info_for_each_camera(run):
    sent = []

    async def send_event(name, data):
        sent.append((name, data))

    run(send_camera_info(worker_config(), SimpleNamespace(send_event=send_event)))
    assert [data["camera"] for _, data in sent] == ["kinect0", "nord"]
    assert all(name == "camera.info" for name, _ in sent)
    assert sent[0][1]["transform"]["orientation"] == [0.0, 15.0, 0.0]
    assert sent[1][1]["transform"] is None
