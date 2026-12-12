"""Kameramodell (M1.5): Bildpunkt → Sehstrahl, mit Tiefe → Raumpunkt.

Lochkameramodell mit radialer und tangentialer Verzerrung (Brown-Conrady,
wie OpenCV: k1, k2, p1, p2, k3). Nur Standardbibliothek, damit es auch im
Kern unter Termux läuft; die Kalibrierung selbst (OpenCV) liegt in
``perception/calibrate.py``.

Kamerakoordinaten wie OpenCV: x nach rechts, y nach unten, z nach vorn
(Blickrichtung), Einheit Meter. Tiefe meint wie bei RGB-D-Kameras den
Abstand entlang z, nicht die Länge des Sehstrahls.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

FORMAT_VERSION = 1
UNDISTORT_ITERATIONS = 20


class CalibrationError(ValueError):
    """Kalibrierdatei fehlt, ist ungültig oder passt nicht zum Bild."""


Vector = tuple[float, float, float]


@dataclass(frozen=True)
class CameraIntrinsics:
    fx: float
    fy: float
    cx: float
    cy: float
    width: int
    height: int
    # k1, k2, p1, p2, k3 (fehlende Werte gelten als 0)
    distortion: tuple[float, ...] = (0.0, 0.0, 0.0, 0.0, 0.0)
    meta: dict[str, Any] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
        for name in ("fx", "fy", "cx", "cy"):
            value = getattr(self, name)
            if not isinstance(value, int | float) or not math.isfinite(value):
                raise CalibrationError(f"{name} muss eine endliche Zahl sein.")
        if self.fx <= 0 or self.fy <= 0:
            raise CalibrationError("fx und fy müssen > 0 sein.")
        if self.width <= 0 or self.height <= 0:
            raise CalibrationError("Bildgröße muss > 0 sein.")
        dist = tuple(float(v) for v in self.distortion)
        if len(dist) > 5 or not all(math.isfinite(v) for v in dist):
            raise CalibrationError("distortion: höchstens 5 endliche Werte.")
        object.__setattr__(self, "distortion", dist + (0.0,) * (5 - len(dist)))

    # -- Erzeugen ------------------------------------------------------------

    @classmethod
    def from_fov(
        cls, width: int, height: int, horizontal_fov_deg: float
    ) -> CameraIntrinsics:
        """Ideale Kamera aus dem horizontalen Bildwinkel (ohne Verzerrung)."""
        if not 0 < horizontal_fov_deg < 180:
            raise CalibrationError("Bildwinkel muss zwischen 0 und 180° liegen.")
        f = (width / 2) / math.tan(math.radians(horizontal_fov_deg) / 2)
        return cls(f, f, width / 2, height / 2, width, height)

    def scaled(self, width: int, height: int) -> CameraIntrinsics:
        """Für eine andere Bildgröße mit gleichem Seitenverhältnis (z. B. 640er
        Verkleinerung des Streams). Verzerrung bleibt gleich."""
        sx, sy = width / self.width, height / self.height
        if abs(sx - sy) > 0.01 * max(sx, sy):
            raise CalibrationError(
                f"Seitenverhältnis {width}×{height} passt nicht zur Kalibrierung "
                f"{self.width}×{self.height}."
            )
        return CameraIntrinsics(
            self.fx * sx,
            self.fy * sy,
            (self.cx + 0.5) * sx - 0.5,
            (self.cy + 0.5) * sy - 0.5,
            width,
            height,
            self.distortion,
            dict(self.meta),
        )

    # -- Abbildung -----------------------------------------------------------

    def _distort(self, x: float, y: float) -> tuple[float, float]:
        k1, k2, p1, p2, k3 = self.distortion
        r2 = x * x + y * y
        radial = 1 + k1 * r2 + k2 * r2 * r2 + k3 * r2 * r2 * r2
        xd = x * radial + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)
        yd = y * radial + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y
        return xd, yd

    def _undistort(self, xd: float, yd: float) -> tuple[float, float]:
        """Umkehr der Verzerrung per Fixpunkt-Iteration (wie cv2.undistortPoints)."""
        if not any(self.distortion):
            return xd, yd
        k1, k2, p1, p2, k3 = self.distortion
        x, y = xd, yd
        for _ in range(UNDISTORT_ITERATIONS):
            r2 = x * x + y * y
            radial = 1 + k1 * r2 + k2 * r2 * r2 + k3 * r2 * r2 * r2
            if radial <= 0:
                raise CalibrationError("Punkt liegt außerhalb des gültigen Bereichs.")
            dx = 2 * p1 * x * y + p2 * (r2 + 2 * x * x)
            dy = p1 * (r2 + 2 * y * y) + 2 * p2 * x * y
            x, y = (xd - dx) / radial, (yd - dy) / radial
        return x, y

    def project(self, point: Vector) -> tuple[float, float]:
        """Raumpunkt (Kamerakoordinaten) → Pixel."""
        x, y, z = point
        if z <= 0:
            raise CalibrationError("Punkt liegt hinter der Kamera (z <= 0).")
        xd, yd = self._distort(x / z, y / z)
        return self.fx * xd + self.cx, self.fy * yd + self.cy

    def pixel_to_ray(self, u: float, v: float) -> Vector:
        """Pixel → Einheitsvektor des Sehstrahls."""
        x, y = self._undistort((u - self.cx) / self.fx, (v - self.cy) / self.fy)
        norm = math.sqrt(x * x + y * y + 1)
        return x / norm, y / norm, 1 / norm

    def pixel_to_point(self, u: float, v: float, depth: float) -> Vector:
        """Pixel + Tiefe (Abstand entlang z, Meter) → Raumpunkt."""
        if not math.isfinite(depth) or depth <= 0:
            raise CalibrationError("Tiefe muss > 0 sein.")
        x, y = self._undistort((u - self.cx) / self.fx, (v - self.cy) / self.fy)
        return x * depth, y * depth, depth

    def normalized_to_pixel(self, x: float, y: float) -> tuple[float, float]:
        """Bildkoordinaten 0…1 (wie MediaPipe-Landmarken) → Pixel."""
        return x * self.width, y * self.height

    def ray_angles(self, u: float, v: float) -> tuple[float, float]:
        """Winkel des Sehstrahls in Grad: (rechts +, unten +) zur Blickrichtung."""
        rx, ry, rz = self.pixel_to_ray(u, v)
        return math.degrees(math.atan2(rx, rz)), math.degrees(math.atan2(ry, rz))

    def fov_deg(self) -> tuple[float, float]:
        """Bildwinkel horizontal und vertikal (ohne Verzerrung)."""
        return (
            math.degrees(2 * math.atan(self.width / (2 * self.fx))),
            math.degrees(2 * math.atan(self.height / (2 * self.fy))),
        )

    # -- Datei ---------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["distortion"] = list(self.distortion)
        data["format"] = FORMAT_VERSION
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CameraIntrinsics:
        if data.get("format") != FORMAT_VERSION:
            raise CalibrationError(f"Unbekanntes Format: {data.get('format')!r}")
        try:
            return cls(
                fx=data["fx"],
                fy=data["fy"],
                cx=data["cx"],
                cy=data["cy"],
                width=int(data["width"]),
                height=int(data["height"]),
                distortion=tuple(data.get("distortion", ())),
                meta=dict(data.get("meta", {})),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise CalibrationError(f"Kalibrierdatei unvollständig: {error}") from error

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False))
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> CameraIntrinsics:
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError as error:
            raise CalibrationError(f"Kalibrierdatei fehlt: {path}") from error
        except (OSError, ValueError) as error:
            raise CalibrationError(f"{path}: nicht lesbar: {error}") from error
        if not isinstance(data, dict):
            raise CalibrationError(f"{path}: JSON-Objekt erwartet")
        return cls.from_dict(data)
