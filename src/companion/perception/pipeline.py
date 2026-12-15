"""Bild-Kette (M1.4): Bildquelle → Pose-Erkennung → Sensordaten.

Unabhängig vom Transportweg: Ergebnisse gehen an einen Rückruf
``emit(event_name, data)``. Gesendet werden

- ``vision.person`` bei Änderung der Personenzahl und spätestens alle
  ``presence_interval`` Sekunden (Lebenszeichen),
- ``vision.pose`` je erkannter Person, höchstens ``max_pose_rate`` Mal pro
  Sekunde (0 = jedes Bild).

Liefert die Quelle RGB-D-Bilder (``RgbdFrame``), ergänzt die Kette die
Position jeder Pose aus der Tiefe (``companion.perception.depth``). Jede
Nachricht trägt die Kamerakennung ``camera`` (M1b.1), falls gesetzt.

Bilder bleiben im Speicher und werden nie gespeichert (CLAUDE.md §8).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Protocol

from companion.core.sensor_schema import SchemaError

from .depth import with_depth
from .schema import PersonPresence, Pose
from .sources import FrameSource

log = logging.getLogger(__name__)

Emit = Callable[[str, dict[str, Any]], None]


class Detector(Protocol):
    name: str

    def detect(
        self, rgb, timestamp_ms: int, captured_at: str | None = None
    ) -> list[Pose]: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class PipelineConfig:
    max_pose_rate: float = 0.0  # Posen je Sekunde, 0 = jedes Bild
    presence_interval: float = 5.0
    stats_interval: float = 60.0


class PosePipeline:
    """Liest Bilder, erkennt Posen und meldet Ergebnisse über ``emit``."""

    def __init__(
        self,
        source: FrameSource,
        detector: Detector,
        emit: Emit,
        sensor: str,
        config: PipelineConfig | None = None,
        clock: Callable[[], float] = time.monotonic,
        camera: str | None = None,
    ):
        self.source = source
        self.camera = camera
        self.detector = detector
        self.emit = emit
        self.sensor = sensor
        self.config = config or PipelineConfig()
        self.clock = clock
        self.stop_event = threading.Event()
        self.frames = 0
        self.poses_sent = 0
        self._count: int | None = None
        self._last_presence = float("-inf")
        self._last_pose = float("-inf")
        self._started = 0.0
        self._last_stats = 0.0
        self._detect_s = 0.0

    def run(self) -> None:
        """Bis zum Ende der Quelle oder ``stop()``. Blockiert (eigener Thread)."""
        self._started = self._last_stats = self.clock()
        timestamp_ms = 0
        while not self.stop_event.is_set():
            frame = self.source.read()
            if frame is None:
                log.warning("Bildquelle beendet: %s", self.source.name)
                return
            # Video-Modus braucht streng steigende Zeitstempel.
            timestamp_ms = max(
                timestamp_ms + 1, int((self.clock() - self._started) * 1000)
            )
            before = self.clock()
            poses = self.detector.detect(
                frame.rgb, timestamp_ms, captured_at=frame.captured_at.isoformat()
            )
            poses = self._complete(poses, frame)
            now = self.clock()
            self._detect_s += now - before
            self.frames += 1
            self._handle(poses, frame.captured_at.isoformat(), now)

    def stop(self) -> None:
        self.stop_event.set()

    def _complete(self, poses: list[Pose], frame) -> list[Pose]:
        """Kamerakennung und (bei RGB-D) Position aus der Tiefe ergänzen."""
        depth = getattr(frame, "depth", None)
        intrinsics = getattr(frame, "intrinsics", None)
        result = []
        for pose in poses:
            try:
                if self.camera is not None and pose.camera is None:
                    pose = replace(pose, camera=self.camera)
                if depth is not None and intrinsics is not None:
                    pose = with_depth(pose, depth, intrinsics)
            except SchemaError as error:
                log.warning("Pose verworfen: %s", error)
                continue
            result.append(pose)
        return result

    def _handle(self, poses: list[Pose], captured_at: str, now: float) -> None:
        count = len(poses)
        if (
            count != self._count
            or now - self._last_presence >= self.config.presence_interval
        ):
            self._send_presence(count, captured_at)
            self._count = count
            self._last_presence = now
        rate = self.config.max_pose_rate
        if poses and (rate <= 0 or now - self._last_pose >= 1 / rate):
            self._last_pose = now
            for pose in poses:
                self.emit(Pose.EVENT_NAME, pose.to_data())
                self.poses_sent += 1
        if now - self._last_stats >= self.config.stats_interval:
            self._log_stats(now)

    def _send_presence(self, count: int, captured_at: str) -> None:
        try:
            presence = PersonPresence(
                sensor=self.sensor,
                captured_at=captured_at,
                count=count,
                camera=self.camera,
            )
        except SchemaError as error:
            log.warning("vision.person verworfen: %s", error)
            return
        self.emit(PersonPresence.EVENT_NAME, presence.to_data())

    def _log_stats(self, now: float) -> None:
        frames = self.frames
        log.info(
            "Pose: %d Bilder, %.1f fps, Erkennung im Mittel %.0f ms, %d Posen",
            frames,
            frames / max(now - self._started, 1e-6),
            self._detect_s / max(frames, 1) * 1000,
            self.poses_sent,
        )
        self._last_stats = now
