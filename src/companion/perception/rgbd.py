"""RGB-D-Quellen (M1b.1): Farbbild und Tiefenbild synchron, mit Intrinsik.

``RgbdFrame`` erweitert ``Frame`` um

- ``depth``: Tiefenbild H×W ``uint16`` in Millimetern entlang der
  Blickrichtung (z), 0 = ungültig (wie Kinect v2 und Orbbec),
- ``intrinsics``: ``CameraIntrinsics`` des Tiefenbilds. Farb- und
  Tiefenbild sind registriert (gleiche Größe, gleiche Intrinsik); bei echter
  Hardware übernimmt das der Treiber bzw. M1b.4.

Beide Bilder haben einen gemeinsamen Aufnahmezeitpunkt.

``MockRgbdSource`` rechnet eine einfache Szene ohne Hardware: ein
quaderförmiger Raum und eine Person als stehender Zylinder, die zwischen zwei
Punkten hin- und hergeht. Die Kamera steht dort, wo ihre Lage
(``CameraTransform``) sie hinstellt; die wahre Personenposition ist pro Bild
in ``person_at`` abrufbar. So lässt sich die ganze Kette Tiefe → Kamerapunkt →
Raumkoordinaten prüfen. Kurzbeschreibung für ``open_frame_source``:
``mock-rgbd``.

numpy wird erst beim Öffnen geladen (Extra ``perception``).
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from companion.core.events import utc_now
from companion.spatial.transform import CameraTransform

from .camera_model import CameraIntrinsics
from .schema import POSE_LANDMARK_NAMES, Landmark, Pose
from .sources import Frame, FrameSource, SourceError

log = logging.getLogger(__name__)

MOCK_SPEC = "mock-rgbd"

# Tiefenkamera ähnlich Kinect v2: 512×424, 70,6° × 60°, 0,5–4,5 m.
MOCK_WIDTH = 512
MOCK_HEIGHT = 424
MOCK_FOV_H_DEG = 70.6
MIN_DEPTH_MM = 500
MAX_DEPTH_MM = 4500

# Standardlage der Mock-Kamera, wenn die Konfiguration keine hat: an der
# Wand x = 0 in 1,8 m Höhe, Blick entlang +x, 15° nach unten.
DEFAULT_MOCK_POSE = CameraTransform(
    camera="mock/rgbd", position=(0.1, 2.0, 1.8), orientation=(0.0, 15.0, 0.0)
)

# Farben je Fläche (RGB)
_COLORS = {
    0: (0, 0, 0),  # nichts getroffen
    1: (128, 128, 128),  # Boden
    2: (230, 230, 230),  # Decke
    3: (210, 190, 160),  # Wände
    4: (200, 40, 40),  # Person
}


@dataclass(frozen=True, slots=True)
class RgbdFrame(Frame):
    depth: Any = None  # numpy.ndarray H×W uint16, Millimeter, 0 = ungültig
    intrinsics: CameraIntrinsics | None = None

    def depth_m(self, u: int, v: int) -> float | None:
        """Tiefe eines Pixels in Metern oder ``None``."""
        value = int(self.depth[v][u])
        return value / 1000 if value else None


@dataclass(frozen=True)
class MockScene:
    """Raum (Meter) und Weg der Person für ``MockRgbdSource``."""

    room: tuple[float, float, float] = (5.0, 4.0, 2.6)
    person_from: tuple[float, float] = (2.0, 1.2)
    person_to: tuple[float, float] = (3.8, 2.8)
    person_radius: float = 0.2
    person_height: float = 1.75
    # Sekunden für einen Weg hin (und ebenso zurück); 0 = Person steht.
    period_s: float = 10.0

    def person_at(self, t: float) -> tuple[float, float]:
        """Position der Person (x, y) nach ``t`` Sekunden."""
        if self.period_s <= 0:
            return self.person_from
        phase = (t / self.period_s) % 2.0
        share = phase if phase <= 1.0 else 2.0 - phase
        (x0, y0), (x1, y1) = self.person_from, self.person_to
        return x0 + (x1 - x0) * share, y0 + (y1 - y0) * share


class MockRgbdSource(FrameSource):
    """Synthetische RGB-D-Kamera ohne Hardware.

    Zeit der Szene = Bildnummer / ``fps``; mit ``realtime`` wartet ``read``
    auf den Bildtakt (für den laufenden Dienst), sonst nicht (Tests).
    Aufnahmezeit = ``start`` + Szenenzeit.
    """

    def __init__(
        self,
        transform: CameraTransform = DEFAULT_MOCK_POSE,
        scene: MockScene | None = None,
        width: int = MOCK_WIDTH,
        height: int = MOCK_HEIGHT,
        fov_h_deg: float = MOCK_FOV_H_DEG,
        fps: float = 15.0,
        realtime: bool = False,
        max_frames: int | None = None,
        start: datetime | None = None,
        sleep: Callable[[float], None] = time.sleep,
        **kw,
    ):
        super().__init__(**kw)
        if fps <= 0:
            raise SourceError("fps muss > 0 sein")
        self.name = MOCK_SPEC
        self.transform = transform
        self.scene = scene or MockScene()
        self.intrinsics = CameraIntrinsics.from_fov(width, height, fov_h_deg)
        self.fps = fps
        self.realtime = realtime
        self.max_frames = max_frames
        self.start = start or datetime.now(UTC)
        self._sleep = sleep
        self._np = None
        self._rays = None
        self._started_wall = 0.0
        self.last_time = 0.0
        self._check_camera_inside()

    def _check_camera_inside(self) -> None:
        for value, size in zip(self.transform.position, self.scene.room, strict=True):
            if not 0 < value < size:
                raise SourceError(
                    f"Mock-Kamera {self.transform.position} liegt nicht im Raum "
                    f"{self.scene.room}."
                )

    def scene_time(self, index: int) -> float:
        return (index - 1) / self.fps

    def person_at(self, index: int) -> tuple[float, float]:
        """Wahre Position (x, y) der Person in Bild ``index`` (ab 1)."""
        return self.scene.person_at(self.scene_time(index))

    def _open(self) -> None:
        try:
            import numpy
        except ImportError as error:
            raise SourceError("numpy fehlt (Extra perception).") from error
        self._np = numpy
        k = self.intrinsics
        us, vs = numpy.meshgrid(
            numpy.arange(k.width, dtype=numpy.float64),
            numpy.arange(k.height, dtype=numpy.float64),
        )
        # Strahl je Pixel in Kamerakoordinaten mit z = 1 (Parameter = Tiefe).
        cam = numpy.stack(
            [(us - k.cx) / k.fx, (vs - k.cy) / k.fy, numpy.ones_like(us)], axis=-1
        )
        rotation = numpy.array(self.transform.rotation)
        self._rays = cam @ rotation.T  # H×W×3 im Raum
        self._started_wall = time.monotonic()

    def read(self) -> RgbdFrame | None:
        if not self.is_open:
            raise SourceError(f"Quelle nicht geöffnet: {self.name}")
        if self.max_frames is not None and self._index >= self.max_frames:
            return None
        index = self._index + 1
        t = self.scene_time(index)
        if self.realtime:
            delay = self._started_wall + t - time.monotonic()
            if delay > 0:
                self._sleep(delay)
        rgb, depth = self.render(self.scene.person_at(t))
        self._index = index
        self.last_time = t
        return RgbdFrame(
            rgb=rgb,
            captured_at=self.start + timedelta(seconds=t),
            index=index,
            depth=depth,
            intrinsics=self.intrinsics,
        )

    def render(self, person: tuple[float, float]):
        """Farb- und Tiefenbild für eine Personenposition (x, y)."""
        np = self._np
        rays = self._rays
        origin = np.array(self.transform.position)
        best = np.full(rays.shape[:2], np.inf)
        label = np.zeros(rays.shape[:2], dtype=np.uint8)

        def take(t, mask, surface):
            nonlocal best
            hit = mask & (t > 0) & (t < best)
            best = np.where(hit, t, best)
            label[hit] = surface

        width, depth_room, height = self.scene.room
        with np.errstate(divide="ignore", invalid="ignore"):
            for axis, plane, surface in (
                (2, 0.0, 1),
                (2, height, 2),
                (0, 0.0, 3),
                (0, width, 3),
                (1, 0.0, 3),
                (1, depth_room, 3),
            ):
                d = rays[..., axis]
                t = (plane - origin[axis]) / d
                take(t, np.isfinite(t), surface)
            # Person: senkrechter Zylinder, Schnitt in der Ebene.
            ox, oy = origin[0] - person[0], origin[1] - person[1]
            dx, dy = rays[..., 0], rays[..., 1]
            a = dx * dx + dy * dy
            b = 2 * (ox * dx + oy * dy)
            c = ox * ox + oy * oy - self.scene.person_radius**2
            disc = b * b - 4 * a * c
            root = np.sqrt(np.maximum(disc, 0.0))
            t = (-b - root) / (2 * a)
            z = origin[2] + t * rays[..., 2]
            take(t, (disc >= 0) & (z >= 0) & (z <= self.scene.person_height), 4)

        depth_mm = np.where(np.isfinite(best), best * 1000.0, 0.0)
        depth_mm = np.round(depth_mm)
        depth_mm[(depth_mm < MIN_DEPTH_MM) | (depth_mm > MAX_DEPTH_MM)] = 0
        palette = np.array([_COLORS[i] for i in range(len(_COLORS))], dtype=np.uint8)
        return palette[label], depth_mm.astype(np.uint16)


# --- Skelett für den Mock-Detektor ------------------------------------------

# (seitlicher Abstand in m, + = links der Person; Höhe als Anteil der Größe)
_SKELETON = {
    "nose": (0.0, 0.94),
    "left_eye_inner": (0.015, 0.955),
    "left_eye": (0.03, 0.955),
    "left_eye_outer": (0.045, 0.955),
    "right_eye_inner": (-0.015, 0.955),
    "right_eye": (-0.03, 0.955),
    "right_eye_outer": (-0.045, 0.955),
    "left_ear": (0.07, 0.94),
    "right_ear": (-0.07, 0.94),
    "mouth_left": (0.025, 0.91),
    "mouth_right": (-0.025, 0.91),
    "left_shoulder": (0.19, 0.82),
    "right_shoulder": (-0.19, 0.82),
    "left_elbow": (0.24, 0.63),
    "right_elbow": (-0.24, 0.63),
    "left_wrist": (0.26, 0.48),
    "right_wrist": (-0.26, 0.48),
    "left_pinky": (0.27, 0.44),
    "right_pinky": (-0.27, 0.44),
    "left_index": (0.26, 0.43),
    "right_index": (-0.26, 0.43),
    "left_thumb": (0.24, 0.45),
    "right_thumb": (-0.24, 0.45),
    "left_hip": (0.11, 0.53),
    "right_hip": (-0.11, 0.53),
    "left_knee": (0.11, 0.29),
    "right_knee": (-0.11, 0.29),
    "left_ankle": (0.11, 0.05),
    "right_ankle": (-0.11, 0.05),
    "left_heel": (0.11, 0.02),
    "right_heel": (-0.11, 0.02),
    "left_foot_index": (0.11, 0.01),
    "right_foot_index": (-0.11, 0.01),
}


class MockPoseDetector:
    """Liefert die Pose der Mock-Person (statt MediaPipe).

    Die Person schaut zur Kamera; die Punkte liegen auf ihrer Vorderseite und
    werden mit Lage und Intrinsik der Mock-Kamera ins Bild projiziert.
    ``position`` bleibt leer: die Tiefe ergänzt die Bild-Kette
    (``companion.perception.depth``).
    """

    def __init__(self, source: MockRgbdSource, sensor: str, camera: str | None = None):
        self.source = source
        self.sensor = sensor
        self.camera = camera
        self.name = "mock-pose"

    def detect(self, rgb, timestamp_ms: int, captured_at: str | None = None):
        scene = self.source.scene
        px, py = scene.person_at(self.source.last_time)
        cx, cy, _ = self.source.transform.position
        # Blick der Person zur Kamera; links der Person = Blick um 90° gedreht.
        heading = math.atan2(cy - py, cx - px)
        lx, ly = -math.sin(heading), math.cos(heading)
        fx, fy = math.cos(heading), math.sin(heading)
        k = self.source.intrinsics
        landmarks = []
        for name in POSE_LANDMARK_NAMES:
            side, share = _SKELETON[name]
            front = scene.person_radius
            point = (
                px + lx * side + fx * front,
                py + ly * side + fy * front,
                share * scene.person_height,
            )
            cam = self.source.transform.to_camera(point)
            if cam[2] <= 0.05:
                return []
            u, v = k.project(cam)
            inside = 0 <= u < k.width and 0 <= v < k.height
            landmarks.append(
                Landmark(u / k.width, v / k.height, 0.0, 1.0 if inside else 0.1)
            )
        hips = [
            landmarks[POSE_LANDMARK_NAMES.index(n)] for n in ("left_hip", "right_hip")
        ]
        if not any(0 <= p.x < 1 and 0 <= p.y < 1 for p in hips):
            return []
        return [
            Pose(
                sensor=self.sensor,
                captured_at=captured_at or utc_now(),
                camera=self.camera,
                person_index=0,
                image_width=k.width,
                image_height=k.height,
                landmarks=tuple(landmarks),
            )
        ]

    def close(self) -> None:
        pass
