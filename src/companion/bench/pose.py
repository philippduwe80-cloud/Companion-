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

from companion.perception.pose import MODEL_URL, MediaPipePoseDetector  # noqa: F401
from companion.perception.schema import Pose
from companion.perception.sources import (
    IMAGE_SUFFIXES,
    SourceError,
    import_cv,
    open_frame_source,
)

from .common import ThermalLog, stats_dict
from .pose_protocol import PoseRecorder

log = logging.getLogger(__name__)


class Detector(Protocol):
    name: str

    def detect(self, rgb, timestamp_ms: int) -> list[Pose]: ...


def _import_cv():
    try:
        return import_cv()
    except SourceError as error:
        raise RuntimeError(str(error)) from error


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
