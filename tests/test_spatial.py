"""Kameralage, Raumkoordinaten und Zusammenführung (M1b.1)."""

import asyncio
import math

import pytest

from companion.config import CameraConfig, ConfigError, build_config
from companion.core.bus import EventBus
from companion.core.events import Event
from companion.core.sensor_schema import SchemaError, parse_sensor_event
from companion.perception.schema import (
    POSE_LANDMARK_COUNT,
    CameraInfo,
    Landmark,
    PersonPresence,
    Pose,
    camera_of,
)
from companion.spatial.cameras import camera_info, transform_from_config
from companion.spatial.fusion import FusionModule
from companion.spatial.transform import (
    BEGINNING,
    CameraTransform,
    TransformError,
    TransformStore,
)


def close(a, b, tol=1e-9):
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


# -- Transformation ----------------------------------------------------------


def test_level_camera_looks_along_x():
    t = CameraTransform("c", (0, 0, 2))
    assert close(t.view_direction(), (1, 0, 0))
    # 1 m vor der Kamera, 1 m rechts im Bild → y = −1 (rechts), gleiche Höhe.
    assert close(t.to_room((1, 0, 1)), (1, -1, 2))
    # Bild unten → Raum tiefer.
    assert close(t.to_room((0, 1, 1)), (1, 0, 1))


def test_yaw_pitch_roll_conventions():
    yaw = CameraTransform("c", (0, 0, 0), (90, 0, 0))
    assert close(yaw.view_direction(), (0, 1, 0))
    pitch = CameraTransform("c", (0, 0, 0), (0, 30, 0))
    assert close(pitch.view_direction(), (math.cos(math.radians(30)), 0, -0.5))
    roll = CameraTransform("c", (0, 0, 0), (0, 0, 10))
    assert roll.to_room((1, 0, 0))[2] < 0  # rechte Kameraseite tiefer


def test_roundtrip_room_camera():
    t = CameraTransform("c", (1.0, 2.0, 1.5), (37, 12, -4))
    point = (2.5, 0.5, 0.8)
    assert close(t.to_room(t.to_camera(point)), point, 1e-9)


def test_transform_validation():
    with pytest.raises(TransformError):
        CameraTransform("", (0, 0, 0))
    with pytest.raises(TransformError):
        CameraTransform("c", (0, 0))
    with pytest.raises(TransformError):
        CameraTransform("c", (0, 0, float("nan")))
    with pytest.raises(TransformError):
        CameraTransform("c", (0, 0, 0), valid_from="2026-12-15T10:00:00")
    with pytest.raises(TransformError):
        CameraTransform.from_dict({"camera": "c"})
    assert CameraTransform("c", (0, 0, 0)).valid_from == BEGINNING


def test_store_lookup_by_time(tmp_path):
    first = CameraTransform("n/c", (0, 0, 1), valid_from="2026-12-01T00:00:00+00:00")
    moved = CameraTransform("n/c", (1, 0, 1), valid_from="2026-12-10T00:00:00+00:00")
    store = TransformStore([moved, first])
    assert store.lookup("n/c", "2026-12-05T00:00:00+00:00") == first
    assert store.lookup("n/c", "2026-12-10T00:00:00+00:00") == moved
    assert store.lookup("n/c") == moved
    with pytest.raises(TransformError, match="erst ab"):
        store.lookup("n/c", "2026-11-01T00:00:00+00:00")
    with pytest.raises(TransformError, match="Keine Lage"):
        store.lookup("x/y")
    assert store.find("x/y") is None
    assert store.add(first) is False  # unverändert
    path = tmp_path / "runtime" / "camera-poses.json"
    store.save(path)
    loaded = TransformStore.load(path)
    assert loaded.history("n/c") == [first, moved]
    assert TransformStore.load(tmp_path / "fehlt.json").cameras() == []
    path.write_text("{}")
    with pytest.raises(TransformError):
        TransformStore.load(path)


# -- Konfiguration -----------------------------------------------------------

KINECT = {
    "id": "kinect0",
    "role": "main",
    "kind": "rgbd",
    "fov_h_deg": 70.6,
    "fov_v_deg": 60.0,
    "position": [0.1, 2.0, 1.8],
    "orientation": [0, 15, 0],
    "pose_since": "2026-12-15T00:00:00+00:00",
}


def test_cameras_from_config():
    config = build_config({"cameras": [KINECT, {"id": "nord", "role": "sub"}]}, env={})
    main, sub = config.cameras
    assert main.id == "kinect0" and main.kind == "rgbd" and main.has_pose
    assert main.position == (0.1, 2.0, 1.8)
    assert sub.role == "sub" and not sub.has_pose
    assert config.vision_cameras() == config.cameras


def test_default_camera_keeps_m1a_behaviour():
    config = build_config({}, env={})
    assert config.cameras == ()
    assert config.vision_cameras() == (CameraConfig(),)
    assert config.vision_cameras()[0].id == "camera"
    assert config.server.max_clock_offset == 0.1


@pytest.mark.parametrize(
    "cameras, message",
    [
        ([{"id": "a"}, {"id": "a", "role": "sub"}], "doppelt"),
        ([{"id": "a"}, {"id": "b"}], "höchstens eine"),
        ([{"id": "a/b"}], "Schrägstriche"),
        ([{"id": "a", "role": "chef"}], "role"),
        ([{"id": "a", "kind": "ir"}], "kind"),
        ([{"id": "a", "fov_h_deg": 200}], "Bildwinkel"),
        ([{"id": "a", "position": [1, 2]}], "position"),
        ([{"id": "a", "orientation": [1]}], "orientation"),
        ([{"id": "a", "pose_since": "bald"}], "pose_since"),
        ([{"id": "a", "pose_since": "2026-12-15T00:00:00"}], "Zeitzone"),
        ([{"id": "a", "position": ["x", 1, 2]}], "Zahlen"),
        ([{"id": "a", "zoom": 2}], "unbekannte"),
        ({"id": "a"}, "Liste"),
    ],
)
def test_camera_config_errors(cameras, message):
    with pytest.raises(ConfigError, match=message):
        build_config({"cameras": cameras}, env={})


def test_max_clock_offset_must_be_positive():
    with pytest.raises(ConfigError, match="max_clock_offset"):
        build_config({"server": {"max_clock_offset": 0}}, env={})


def test_camera_info_from_config():
    camera = build_config({"cameras": [KINECT]}, env={}).cameras[0]
    info = camera_info("tower", camera)
    assert info.sensor == "tower/kinect0" and info.camera == "kinect0"
    data = info.to_data()
    assert data["transform"]["position"] == [0.1, 2.0, 1.8]
    assert parse_sensor_event("camera.info", data) == info
    transform = transform_from_config("tower", camera)
    assert transform.camera == "tower/kinect0"
    assert transform_from_config("tower", CameraConfig()) is None
    assert camera_info("n", CameraConfig()).transform is None


# -- Schema --------------------------------------------------------------------


def landmarks():
    return [Landmark(0.5, 0.5, 0.0, 1.0)] * POSE_LANDMARK_COUNT


def pose(**kw):
    values = dict(
        sensor="w/kinect0",
        captured_at="2026-12-15T12:00:00+00:00",
        person_index=0,
        image_width=512,
        image_height=424,
        landmarks=landmarks(),
    )
    values.update(kw)
    return Pose(**values)


def test_camera_field_in_vision_messages():
    data = pose(camera="kinect0").to_data()
    assert parse_sensor_event("vision.pose", data).camera == "kinect0"
    # Ohne camera (Stand M1a) gilt der Teil nach dem Schrägstrich.
    old = pose().to_data()
    del old["camera"]
    assert parse_sensor_event("vision.pose", old).camera is None
    assert camera_of("w/camera", None) == "camera"
    assert camera_of("w/camera", "kinect0") == "kinect0"
    with pytest.raises(SchemaError):
        pose(camera="a/b")
    presence = PersonPresence(
        sensor="w/k", captured_at="2026-12-15T12:00:00+00:00", count=1, camera="k"
    )
    assert parse_sensor_event("vision.person", presence.to_data()) == presence


@pytest.mark.parametrize(
    "transform",
    [
        "x",
        {"position": [0, 0], "orientation": [0, 0, 0], "valid_from": "x"},
        {"position": [0, 0, 0], "orientation": [0, 0, 0]},
        {"position": [0, 0, 0], "orientation": [0, 0, 0], "valid_from": "x"},
        {"position": [0, 0, 0], "orientation": [0, 0, 0], "foo": 1},
    ],
)
def test_camera_info_rejects_bad_transform(transform):
    with pytest.raises(SchemaError):
        CameraInfo(
            sensor="w/k",
            captured_at="2026-12-15T12:00:00+00:00",
            camera="k",
            role="main",
            kind="rgbd",
            transform=transform,
        )


# -- Zusammenführung -------------------------------------------------------------


def info_event(node="w", **kw):
    data = dict(
        sensor=f"{node}/kinect0",
        captured_at="2026-12-15T11:00:00+00:00",
        camera="kinect0",
        role="main",
        kind="rgbd",
        transform={
            "position": [0.0, 0.0, 2.0],
            "orientation": [0.0, 0.0, 0.0],
            "valid_from": "2026-12-15T00:00:00+00:00",
        },
    )
    data.update(kw)
    return Event(source=node, name="camera.info", payload=data)


def test_fusion_passes_through_in_room_coordinates(run):
    async def scenario():
        bus = EventBus()
        out = bus.subscribe("spatial.person")
        presence_out = bus.subscribe("spatial.presence")
        fusion = FusionModule(bus, "server", clock_offset=lambda node: 0.5)
        await fusion.start()
        await bus.publish(info_event())
        await asyncio.sleep(0.01)
        await bus.publish(
            Event(
                source="w",
                name="vision.pose",
                payload=pose(
                    camera="kinect0",
                    position=(1.0, 0.0, 3.0),
                    position_status="observed",
                ).to_data(),
                confidence=0.9,
            )
        )
        event = await asyncio.wait_for(out.get(), 2)
        data = event.payload
        assert data["camera"] == "w/kinect0" and data["cameras"] == ["w/kinect0"]
        assert data["camera_role"] == "main" and data["fused"] is False
        assert data["position"] == [3.0, -1.0, 2.0]
        assert data["position_status"] == "observed"
        assert data["camera_position"] == [1.0, 0.0, 3.0]
        assert data["captured_at"] == "2026-12-15T11:59:59.500000+00:00"
        assert data["clock_offset_s"] == 0.5
        assert event.confidence == 0.9
        presence = PersonPresence(
            sensor="w/kinect0",
            captured_at="2026-12-15T12:00:00+00:00",
            count=2,
            camera="kinect0",
        )
        await bus.publish(Event("w", "vision.person", presence.to_data()))
        event = await asyncio.wait_for(presence_out.get(), 2)
        assert event.payload["count"] == 2
        assert fusion.snapshot()["forwarded"] == 2
        await fusion.stop()

    run(scenario())


def test_fusion_without_pose_keeps_position_unknown(run):
    async def scenario():
        fusion = FusionModule(EventBus(), "server")
        # M1a-Worker: kein camera.info, keine Position.
        old = pose(sensor="nord2-02/camera").to_data()
        del old["camera"]
        result = fusion.person(parse_sensor_event("vision.pose", old), "nord2-02")
        assert result["camera"] == "nord2-02/camera"
        assert result["position"] is None and result["position_status"] == "unknown"
        assert result["clock_offset_s"] is None
        # Position in Kamerakoordinaten, aber Kamera nicht eingemessen.
        with_position = pose(position=(0.0, 0.0, 2.0), position_status="observed")
        result = fusion.person(with_position, "w")
        assert result["position"] is None
        assert result["camera_position"] == [0.0, 0.0, 2.0]

    run(scenario())


def test_fusion_uses_pose_valid_at_capture_time(run):
    async def scenario():
        fusion = FusionModule(EventBus(), "server")
        await fusion.handle(info_event())
        moved = info_event()
        moved.payload["transform"] = {
            "position": [5.0, 0.0, 2.0],
            "orientation": [0.0, 0.0, 0.0],
            "valid_from": "2026-12-15T12:00:00+00:00",
        }
        await fusion.handle(moved)
        early = pose(
            camera="kinect0",
            captured_at="2026-12-15T11:00:00+00:00",
            position=(0.0, 0.0, 1.0),
            position_status="observed",
        )
        late = pose(
            camera="kinect0",
            captured_at="2026-12-15T13:00:00+00:00",
            position=(0.0, 0.0, 1.0),
            position_status="observed",
        )
        assert fusion.person(early, "w")["position"] == [1.0, 0.0, 2.0]
        assert fusion.person(late, "w")["position"] == [6.0, 0.0, 2.0]

    run(scenario())


def test_fusion_drops_invalid_and_warns_on_two_mains(run, caplog):
    async def scenario():
        bus = EventBus()
        out = bus.subscribe("spatial.person")
        fusion = FusionModule(bus, "server")
        await fusion.handle(Event("w", "vision.pose", {"sensor": "w/k"}))
        assert fusion.dropped == 1 and out.empty()
        await fusion.handle(info_event("a"))
        with caplog.at_level("WARNING"):
            await fusion.handle(info_event("b"))
        assert "Mehrere Hauptkameras" in caplog.text
        assert set(fusion.snapshot()["cameras"]) == {"a/kinect0", "b/kinect0"}

    run(scenario())


def test_worker_sends_camera_info_after_connect(run):
    from companion.core.registry import WorkerRegistry
    from companion.device.server import WorkerServer

    from .conftest import wait_until
    from .test_network import make_worker

    async def scenario():
        bus = EventBus()
        fusion = FusionModule(bus, "server")
        await fusion.start()
        server = WorkerServer(WorkerRegistry(), bus=bus, host="127.0.0.1", port=0)
        await server.start()
        worker = make_worker(server.bound_port, node_id="tower")
        info = info_event("tower").payload

        async def hook():
            await worker.send_event("camera.info", info)

        worker.on_connect.append(hook)
        job = asyncio.create_task(worker.run())
        await wait_until(lambda: "tower/kinect0" in fusion.cameras)
        assert fusion.store.find("tower/kinect0") is not None
        worker.stop()
        await job
        await server.stop()
        await fusion.stop()

    run(scenario())
