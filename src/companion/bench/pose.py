"""Pose-Messung: wie viele Bilder pro Sekunde schafft MediaPipe auf dem Gerät?

Läuft in Debian-proot (Extra ``perception``: OpenCV, MediaPipe, numpy).
Quellen: ``synthetic`` (Rauschen, keine Person – nur Personensuche), ein
Foto (.jpg/.png, endlos wiederholt), eine Videodatei, eine Kamera-Nummer
oder ein Stream wie ``http://<handy>:8080/video`` (App „IP Webcam“).
Bilder werden nur im
Speicher verarbeitet, nie gespeichert.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Protocol

from companion.core.events import utc_now
from companion.core.sensor_schema import SchemaError
from companion.perception.schema import Pose
from companion.perception.sources import (
    IMAGE_SUFFIXES,
    SourceError,
    import_cv,
    open_frame_source,
)

from .common import VENV_HINT, ThermalLog, stats_dict
from .pose_protocol import PoseRecorder

log = logging.getLogger(__name__)

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_{variant}/float16/latest/pose_landmarker_{variant}.task"
)


class Detector(Protocol):
    name: str

    def detect(self, rgb, timestamp_ms: int) -> list[Pose]: ...


def _import_cv():
    try:
        return import_cv()
    except SourceError as error:
        raise RuntimeError(str(error)) from error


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

    def detect(self, rgb, timestamp_ms: int) -> list[Pose]:
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
        result = self.landmarker.detect_for_video(image, timestamp_ms)
        height, width = rgb.shape[:2]
        captured_at = utc_now()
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


def measure(
    detector: Detector,
    frames: Iterator[Any],
    duration: float,
    warmup: int = 5,
    clock=time.monotonic,
    thermal: ThermalLog | None = None,
    observer=None,
) -> dict[str, Any]:
    """Misst Holen und Erkennen je Bild getrennt über ``duration`` Sekunden.

    ``observer(index, rgb, poses, detect_ms, t_s)`` wird je Bild aufgerufen
    (Protokoll/Skelett-Bilder); seine Zeit zählt nicht zur Erkennung.
    """
    capture_ms: list[float] = []
    detect_ms: list[float] = []
    with_person = 0
    payload_bytes: list[float] = []
    frame_size = None
    timestamp_ms = 0
    processed = 0

    started = clock()
    while True:
        before = clock()
        try:
            rgb = next(frames)
        except StopIteration:
            break
        fetched = clock()
        timestamp_ms += 33  # Video-Modus braucht steigende Zeitstempel
        poses = detector.detect(rgb, timestamp_ms)
        done = clock()
        processed += 1
        frame_size = [int(rgb.shape[1]), int(rgb.shape[0])]
        if observer is not None:
            observer(processed, rgb, poses, (done - fetched) * 1000, done - started)
        if processed > warmup:
            capture_ms.append((fetched - before) * 1000)
            detect_ms.append((done - fetched) * 1000)
            if poses:
                with_person += 1
                payload_bytes.append(len(json.dumps(poses[0].to_data())))
        if thermal is not None:
            thermal.maybe_sample()
        if clock() - started >= duration:
            break

    elapsed = clock() - started
    measured = len(detect_ms)
    return {
        "detector": detector.name,
        "frame_size": frame_size,
        "frames": processed,
        "elapsed_s": round(elapsed, 2),
        "fps": round(processed / elapsed, 2) if elapsed else None,
        "capture_ms": stats_dict(capture_ms),
        "detect_ms": stats_dict(detect_ms),
        "frames_with_person": with_person,
        "person_ratio": round(with_person / measured, 3) if measured else None,
        "pose_payload_bytes": stats_dict(payload_bytes, 0),
        "schema_errors": getattr(detector, "schema_errors", 0),
    }


def run(args) -> dict[str, Any]:
    source = open_frame_source(args.source, args.width)
    try:
        source.open()
    except SourceError as error:
        raise RuntimeError(str(error)) from error
    frames = (frame.rgb for frame in source.frames())
    try:
        detector = MediaPipePoseDetector(Path(args.model), args.num_poses)
    except RuntimeError:
        source.close()
        raise
    thermal = ThermalLog(interval=30.0)
    thermal.maybe_sample(force=True)
    recorder = None
    if args.protocol or args.snapshot_every:
        cv2, _ = _import_cv()
        recorder = PoseRecorder(
            Path(args.out), args.protocol, args.snapshot_every, cv2=cv2
        )
    try:
        result = measure(
            detector, frames, args.duration, thermal=thermal, observer=recorder
        )
    finally:
        detector.close()
        source.close()
        if recorder is not None:
            recording = recorder.close()
    thermal.maybe_sample(force=True)
    if recorder is not None:
        result["recording"] = recording
    if args.source == "synthetic" or args.source.lower().endswith(IMAGE_SUFFIXES):
        result["source"] = "synthetic" if args.source == "synthetic" else "image"
    else:
        result["source"] = "camera/stream"
    result["temperatures"] = thermal.samples
    return result
