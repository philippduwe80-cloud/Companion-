"""Pose-Erkennung mit MediaPipe Pose Landmarker (CPU, Video-Modus).

Braucht das Extra ``perception`` (Debian-proot, D7); MediaPipe wird erst im
Konstruktor geladen. Ergebnis sind geprüfte ``Pose``-Sensordaten.
"""

from __future__ import annotations

import logging
from pathlib import Path

from companion.core.events import utc_now
from companion.core.sensor_schema import SchemaError

from .schema import Pose

log = logging.getLogger(__name__)

VENV_HINT = (
    "In Debian die Umgebung aktivieren: . ~/.venvs/companion/bin/activate "
    "(fehlt sie ganz: scripts/proot/setup-sensors.sh)"
)

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_{variant}/float16/latest/pose_landmarker_{variant}.task"
)


class MediaPipePoseDetector:
    """MediaPipe Pose Landmarker im Video-Modus (CPU)."""

    def __init__(self, model: Path, num_poses: int = 1, sensor: str = "bench/camera"):
        try:
            import mediapipe as mp
        except ImportError as error:
            raise RuntimeError(f"MediaPipe fehlt. {VENV_HINT}") from error
        if not model.is_file():
            raise RuntimeError(
                f"Modell fehlt: {model}. Download: {MODEL_URL.format(variant='lite')}"
            )
        self.mp = mp
        self.sensor = sensor
        self.schema_errors = 0
        self.name = f"mediapipe-{mp.__version__}/{model.stem}"
        vision = mp.tasks.vision
        options = vision.PoseLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=num_poses,
        )
        try:
            self.landmarker = vision.PoseLandmarker.create_from_options(options)
        except OSError as error:
            raise RuntimeError(
                f"MediaPipe-Bibliothek nicht ladbar ({error}). In Debian: "
                "apt install libegl1 libgles2"
            ) from error

    def detect(
        self, rgb, timestamp_ms: int, captured_at: str | None = None
    ) -> list[Pose]:
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
        result = self.landmarker.detect_for_video(image, timestamp_ms)
        height, width = rgb.shape[:2]
        captured_at = captured_at or utc_now()
        poses = []
        for index, points in enumerate(result.pose_landmarks):
            world = (
                result.pose_world_landmarks[index]
                if index < len(result.pose_world_landmarks)
                else None
            )
            try:
                pose = Pose(
                    sensor=self.sensor,
                    captured_at=captured_at,
                    person_index=index,
                    image_width=width,
                    image_height=height,
                    landmarks=[_point(p) for p in points],
                    world_landmarks=[_point(p) for p in world] if world else None,
                )
            except SchemaError as error:
                # Messung nicht abbrechen; Fehler zählen und einmal melden.
                self.schema_errors += 1
                if self.schema_errors == 1:
                    log.warning("Pose passt nicht zum Schema: %s", error)
                continue
            poses.append(pose)
        return poses

    def close(self) -> None:
        self.landmarker.close()


def _point(landmark) -> dict[str, float]:
    visibility = landmark.visibility
    return {
        "x": float(landmark.x),
        "y": float(landmark.y),
        "z": float(landmark.z),
        "visibility": min(1.0, max(0.0, float(visibility or 0.0))),
    }
