"""Tests für das Sensorschema (Bild, Audio, Sprache, Sensorzustand)."""

import json

import pytest

from companion.core.sensor_schema import (
    SENSOR_SCHEMA_VERSION,
    SchemaError,
    SensorState,
    is_sensor_event,
    parse_sensor_event,
    sensor_event,
    sensor_event_names,
)
from companion.perception.schema import (
    POSE_LANDMARK_COUNT,
    POSE_LANDMARK_NAMES,
    Landmark,
    PersonPresence,
    Pose,
)
from companion.voice.schema import AudioLevel, Transcript, VoiceActivity

T0 = "2026-12-08T10:00:00+00:00"
T1 = "2026-12-08T11:00:03+01:00"  # 3 s nach T0, andere Zeitzone


def points(x=0.5, y=0.5, count=POSE_LANDMARK_COUNT):
    return [{"x": x, "y": y, "z": 0.0, "visibility": 0.9} for _ in range(count)]


def pose_data(**overrides):
    data = {
        "sensor": "nord2-02/camera0",
        "captured_at": T0,
        "person_index": 0,
        "image_width": 640,
        "image_height": 480,
        "landmarks": points(),
    }
    data.update(overrides)
    return data


def test_registry_lists_all_events():
    assert sensor_event_names() == [
        "audio.level",
        "audio.vad",
        "camera.info",
        "sensor.state",
        "speech.transcript",
        "vision.person",
        "vision.pose",
    ]
    assert is_sensor_event("vision.pose")
    assert not is_sensor_event("system.startup")
    with pytest.raises(SchemaError, match="Unbekanntes"):
        parse_sensor_event("vision.unknown", {})


def test_duplicate_registration_rejected():
    with pytest.raises(ValueError, match="bereits registriert"):
        sensor_event("vision.pose")(SensorState)


@pytest.mark.parametrize(
    "instance",
    [
        AudioLevel.now(sensor="m", rms_dbfs=-40.0, peak_dbfs=-20.0, window_ms=1000.0),
        VoiceActivity.now(sensor="m", active=True),
        VoiceActivity.now(sensor="m", active=False, duration_s=2.5),
        Transcript(
            sensor="m",
            captured_at=T0,
            text="Hallo Welt",
            language="de",
            ended_at=T1,
            model="whisper.cpp/small",
            processing_s=1.2,
        ),
        PersonPresence.now(sensor="c", count=2),
        SensorState.now(
            sensor="c", sensor_type="camera", enabled=True, recording=False
        ),
        Pose(**pose_data()),
        Pose(
            **pose_data(
                world_landmarks=points(0.1, -0.4),
                position=[0.2, 0.0, 2.5],
                position_status="assumed",
            )
        ),
    ],
)
def test_roundtrip_through_json(instance):
    data = json.loads(json.dumps(instance.to_data()))
    assert data["schema"] == SENSOR_SCHEMA_VERSION
    assert parse_sensor_event(instance.EVENT_NAME, data) == instance


def test_pose_payload_is_small_and_named():
    pose = Pose(**pose_data(world_landmarks=points()))
    assert isinstance(pose.landmarks[0], Landmark)
    assert len(json.dumps(pose.to_data())) < 8 * 1024
    assert pose.landmark("nose") == pose.landmarks[0]
    assert POSE_LANDMARK_NAMES[11] == "left_shoulder"


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("vision.pose", pose_data(sensor=""), "sensor"),
        ("vision.pose", pose_data(captured_at="gestern"), "ISO-8601"),
        ("vision.pose", pose_data(captured_at="2026-12-08T10:00:00"), "Zeitzone"),
        ("vision.pose", pose_data(schema=2), "Sensorschema-Version"),
        ("vision.pose", pose_data(extra=1), "Unbekannte Felder: extra"),
        ("vision.pose", pose_data(landmarks=points(count=17)), "33 Punkte"),
        ("vision.pose", pose_data(landmarks=points(x=50.0)), "außerhalb"),
        ("vision.pose", pose_data(landmarks=[1] * 33), "Objekt"),
        ("vision.pose", pose_data(image_width=0), "image_width"),
        ("vision.pose", pose_data(position=[1, 2, 3]), "unknown"),
        (
            "vision.pose",
            pose_data(position=[1, 2], position_status="assumed"),
            "drei Werte",
        ),
        ("vision.pose", pose_data(position_status="assumed"), "Ohne position"),
        ("vision.pose", pose_data(position_status="sicher"), "position_status"),
        ("vision.person", {"sensor": "c", "captured_at": T0, "count": -1}, ">= 0"),
        ("vision.person", {"sensor": "c", "captured_at": T0, "count": True}, "ganze"),
        ("vision.person", {"sensor": "c", "captured_at": T0}, "fehlen"),
        (
            "audio.level",
            {
                "sensor": "m",
                "captured_at": T0,
                "rms_dbfs": -10.0,
                "peak_dbfs": -20.0,
                "window_ms": 100,
            },
            "peak_dbfs",
        ),
        (
            "audio.level",
            {
                "sensor": "m",
                "captured_at": T0,
                "rms_dbfs": float("nan"),
                "peak_dbfs": -20.0,
                "window_ms": 100,
            },
            "endlich",
        ),
        (
            "audio.vad",
            {"sensor": "m", "captured_at": T0, "active": True, "duration_s": 1.0},
            "nur beim Ende",
        ),
        (
            "speech.transcript",
            {
                "sensor": "m",
                "captured_at": T1,
                "text": "x",
                "language": "de",
                "ended_at": "2026-12-08T10:00:01+00:00",
                "model": "m",
                "processing_s": 1.0,
            },
            "vor captured_at",
        ),
        (
            "sensor.state",
            {
                "sensor": "c",
                "captured_at": T0,
                "sensor_type": "camera",
                "enabled": False,
                "recording": True,
            },
            "recording",
        ),
        (
            "sensor.state",
            {
                "sensor": "c",
                "captured_at": T0,
                "sensor_type": "lidar",
                "enabled": True,
                "recording": False,
            },
            "sensor_type",
        ),
        ("sensor.state", "kein Objekt", "Objekt"),
    ],
)
def test_invalid_data_rejected(name, data, message):
    with pytest.raises(SchemaError, match=message):
        parse_sensor_event(name, data)


def test_pose_accepts_points_estimated_outside_the_image():
    # Halbkörper im Bild: Füße liegen geschätzt weit unterhalb (wie auf nord2-02).
    pose = Pose(**pose_data(landmarks=points(x=-0.3, y=2.6)))
    assert pose.landmark("left_ankle").y == 2.6
