"""Vorführdaten für das Dashboard ohne Server und Sensoren (``--demo``).

Erzeugt Feed-Zeilen wie ``feed.DashboardModule``: Knoten, Pegel,
Sprachaktivität, Transkripte und eine winkende Strichfigur. Nur zum
Ausprobieren der Seite und für Tests.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from typing import Any

from companion.core.events import utc_now

# Grundhaltung (normierte Bildkoordinaten) der 33 MediaPipe-Punkte, grob.
_BASE = [
    (0.50, 0.18), (0.49, 0.16), (0.48, 0.16), (0.47, 0.16), (0.51, 0.16),
    (0.52, 0.16), (0.53, 0.16), (0.45, 0.17), (0.55, 0.17), (0.49, 0.21),
    (0.51, 0.21), (0.42, 0.30), (0.58, 0.30), (0.38, 0.42), (0.62, 0.42),
    (0.36, 0.53), (0.64, 0.53), (0.35, 0.56), (0.65, 0.56), (0.355, 0.56),
    (0.645, 0.56), (0.365, 0.55), (0.635, 0.55), (0.45, 0.55), (0.55, 0.55),
    (0.45, 0.72), (0.55, 0.72), (0.45, 0.88), (0.55, 0.88), (0.44, 0.90),
    (0.56, 0.90), (0.47, 0.92), (0.57, 0.92),
]  # fmt: skip
_TEXTS = [
    "Wo liegt der Akkuschrauber?",
    "Mach bitte das Licht in der Werkstatt an.",
    "Wie spät ist es?",
]


def _event(name: str, source: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "event",
        "name": name,
        "source": source,
        "created_at": utc_now(),
        "confidence": None,
        "payload": {"captured_at": utc_now(), "schema": 1, **payload},
    }


def pose_points(t: float) -> list[dict[str, float]]:
    """Strichfigur, die mit dem rechten Arm (Bildseite links) winkt."""
    points = [list(p) for p in _BASE]
    angle = math.radians(200 + 40 * math.sin(t * 3))
    shoulder = points[11]
    for index, length in ((13, 0.13), (15, 0.24)):
        points[index] = [
            shoulder[0] + length * math.cos(angle),
            shoulder[1] + length * math.sin(angle),
        ]
    for index in (17, 19, 21):
        points[index] = [points[15][0] - 0.01, points[15][1] - 0.02]
    sway = 0.01 * math.sin(t)
    return [{"x": x + sway, "y": y, "z": 0.0, "visibility": 0.95} for x, y in points]


def demo_lines(
    node: str = "demo-01", fps: float = 8.0, controls: bool = False
) -> Iterator[tuple[float, dict]]:
    """Endlose Folge ``(wartezeit_s, zeile)``."""
    yield (
        0.0,
        {
            "type": "hello",
            "node": node,
            "token": "",
            "feed_version": 1,
            "controls": controls,
        },
    )
    for sensor, kind, source in (
        (f"{node}/mic0", "microphone", f"{node}/microphone"),
        ("demo-02/camera", "camera", "demo-02"),
    ):
        yield (
            0.0,
            _event(
                "sensor.state",
                source,
                {
                    "sensor": sensor,
                    "sensor_type": kind,
                    "enabled": True,
                    "recording": True,
                },
            ),
        )
    step = 1.0 / fps
    tick = 0
    while True:
        t = tick * step
        if tick % int(2 * fps) == 0:
            yield (
                0.0,
                {
                    "type": "snapshot",
                    "node": node,
                    "workers": {
                        "demo-02": {
                            "device_model": "OnePlus Nord 2 5G",
                            "status": "online",
                            "last_seen": utc_now(),
                            "resources": {"ram_available_mb": 5120},
                            "capabilities": [{"name": "vision"}],
                            "connect_count": 1,
                        }
                    },
                    "modules": {
                        "heartbeat": {"status": "running", "restarts": 0},
                        "voice": {"status": "running", "restarts": 0},
                    },
                },
            )
        if tick % int(fps) == 0:
            rms = -48 + 18 * max(0.0, math.sin(t / 2))
            yield (
                0.0,
                _event(
                    "audio.level",
                    f"{node}/microphone",
                    {
                        "sensor": f"{node}/mic0",
                        "rms_dbfs": rms,
                        "peak_dbfs": rms + 9,
                        "window_ms": 1000,
                    },
                ),
            )
        phase = tick % int(10 * fps)
        if phase == int(2 * fps):
            yield (
                0.0,
                _event(
                    "audio.vad",
                    f"{node}/microphone",
                    {"sensor": f"{node}/mic0", "active": True},
                ),
            )
        if phase == int(4 * fps):
            yield (
                0.0,
                _event(
                    "audio.vad",
                    f"{node}/microphone",
                    {"sensor": f"{node}/mic0", "active": False, "duration_s": 2.0},
                ),
            )
            text = _TEXTS[(tick // int(10 * fps)) % len(_TEXTS)]
            yield (
                0.0,
                _event(
                    "speech.transcript",
                    f"{node}/microphone",
                    {
                        "sensor": f"{node}/mic0",
                        "text": text,
                        "language": "de",
                        "ended_at": utc_now(),
                        "model": "demo",
                        "processing_s": 0.9,
                    },
                ),
            )
        if tick % int(5 * fps) == 0:
            yield (
                0.0,
                _event(
                    "vision.person", "demo-02", {"sensor": "demo-02/camera", "count": 1}
                ),
            )
        yield (
            step,
            _event(
                "vision.pose",
                "demo-02",
                {
                    "sensor": "demo-02/camera",
                    "person_index": 0,
                    "image_width": 640,
                    "image_height": 480,
                    "landmarks": pose_points(t),
                },
            ),
        )
        tick += 1
