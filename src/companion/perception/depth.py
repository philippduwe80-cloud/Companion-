"""Tiefe zur Pose (M1b.1, vorläufig): Personenposition in Kamerakoordinaten.

Nimmt die Mitte zwischen den Hüftpunkten einer Pose, liest dort die Tiefe
(Median der gültigen Werte in einem kleinen Fenster) und rechnet mit der
Intrinsik einen Punkt in Kamerakoordinaten (Meter, x rechts, y unten,
z vorn). Der Punkt liegt auf der Körperoberfläche, nicht im Körper.
``position_status`` ist dann ``observed``.

Ausbau mit Landmarken + Tiefe für alle Punkte und Plausibilitätsprüfung
folgt in M1b.6. Nur Standardbibliothek bis auf den Zugriff auf das
Tiefenbild (numpy-Array oder Liste von Zeilen).
"""

from __future__ import annotations

import statistics
from dataclasses import replace

from .camera_model import CalibrationError, CameraIntrinsics
from .schema import Pose

DEFAULT_WINDOW = 5  # Pixel Kantenlänge (ungerade)


def sample_depth(
    depth, u: float, v: float, window: int = DEFAULT_WINDOW
) -> float | None:
    """Median der gültigen Tiefe (mm, > 0) um Pixel (u, v), in Metern."""
    height, width = len(depth), len(depth[0])
    cu, cv = round(u), round(v)
    half = window // 2
    values = [
        int(depth[y][x])
        for y in range(max(cv - half, 0), min(cv + half + 1, height))
        for x in range(max(cu - half, 0), min(cu + half + 1, width))
        if int(depth[y][x]) > 0
    ]
    if not values:
        return None
    return statistics.median(values) / 1000


def person_position(
    pose: Pose, depth, intrinsics: CameraIntrinsics
) -> tuple[float, float, float] | None:
    """Kamerapunkt der Hüftmitte oder ``None`` (außerhalb, keine Tiefe)."""
    left, right = pose.landmark("left_hip"), pose.landmark("right_hip")
    x, y = (left.x + right.x) / 2, (left.y + right.y) / 2
    if not (0 <= x < 1 and 0 <= y < 1):
        return None
    u, v = intrinsics.normalized_to_pixel(x, y)
    meters = sample_depth(depth, u, v)
    if meters is None:
        return None
    try:
        return intrinsics.pixel_to_point(u, v, meters)
    except CalibrationError:
        return None


def with_depth(pose: Pose, depth, intrinsics: CameraIntrinsics) -> Pose:
    """Pose mit Position aus der Tiefe; ohne Tiefe unverändert."""
    if pose.position is not None:
        return pose
    position = person_position(pose, depth, intrinsics)
    if position is None:
        return pose
    return replace(
        pose,
        position=tuple(round(value, 4) for value in position),
        position_status="observed",
    )
