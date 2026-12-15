"""Kameralage im Raum als zeitgestempelte Transformation (M1b.1, tf2-artig).

Koordinatensysteme:

- **Raum** (``room``): rechtshändig, Meter, x und y waagerecht, z nach oben
  (wie ROS REP 103). Wo der Ursprung liegt und wohin x zeigt, legt die
  Einmessung fest (M1b.5), z. B. eine Zimmerecke auf dem Boden.
- **Kamera** (optisch, wie OpenCV und ``camera_model``): x nach rechts,
  y nach unten, z in Blickrichtung.

Die Lage einer Kamera ist ``position`` (Meter, Raum) und ``orientation``
(Grad) als Gieren, Nicken, Rollen ihrer Blickrichtung:

- Gieren (yaw): Drehung um die Raum-z-Achse; 0° = Blick entlang +x,
  90° = Blick entlang +y.
- Nicken (pitch): positiv = nach unten geneigt.
- Rollen (roll): Drehung um die Blickrichtung, positiv = rechte Seite der
  Kamera tiefer (von hinten gesehen im Uhrzeigersinn gekippt).

Jede Lage hat ``valid_from``: ab diesem Zeitpunkt gilt sie. Die Lage zu einer
Aufnahme ist die jüngste mit ``valid_from <= captured_at``. So bleibt eine
Position auch dann richtig, wenn eine Kamera später verschoben und neu
eingemessen wird – auch bei fester Montage wird die Lage so geführt.
"""

from __future__ import annotations

import bisect
import json
import logging
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

Vector = tuple[float, float, float]
Matrix = tuple[Vector, Vector, Vector]

# Ohne Zeitpunkt gilt eine Lage „schon immer“.
BEGINNING = datetime(1970, 1, 1, tzinfo=UTC)
FORMAT_VERSION = 1


class TransformError(ValueError):
    """Lage ungültig oder für den Zeitpunkt unbekannt."""


def _matmul(a: Matrix, b: Matrix) -> Matrix:
    return tuple(  # type: ignore[return-value]
        tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))
        for i in range(3)
    )


def _apply(m: Matrix, v: Vector) -> Vector:
    return tuple(sum(m[i][k] * v[k] for k in range(3)) for i in range(3))  # type: ignore[return-value]


def _transpose(m: Matrix) -> Matrix:
    return tuple(tuple(m[j][i] for j in range(3)) for i in range(3))  # type: ignore[return-value]


def _rot_x(angle: float) -> Matrix:
    c, s = math.cos(angle), math.sin(angle)
    return ((1.0, 0.0, 0.0), (0.0, c, -s), (0.0, s, c))


def _rot_y(angle: float) -> Matrix:
    c, s = math.cos(angle), math.sin(angle)
    return ((c, 0.0, s), (0.0, 1.0, 0.0), (-s, 0.0, c))


def _rot_z(angle: float) -> Matrix:
    c, s = math.cos(angle), math.sin(angle)
    return ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))


# Optische Achsen → Körperachsen der Kamera (x vorn, y links, z oben):
# vorn = optisch z, links = −optisch x, oben = −optisch y.
OPTICAL_TO_BODY: Matrix = ((0.0, 0.0, 1.0), (-1.0, 0.0, 0.0), (0.0, -1.0, 0.0))


def _time(value: str | datetime | None) -> datetime:
    if value is None or value == "":
        return BEGINNING
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(value)
        except (TypeError, ValueError) as error:
            raise TransformError(f"Kein ISO-8601-Zeitpunkt: {value!r}") from error
    if parsed.tzinfo is None:
        raise TransformError(f"Zeitpunkt ohne Zeitzone: {value!r}")
    return parsed


def _vector(value: Any, name: str) -> Vector:
    if not isinstance(value, list | tuple) or len(value) != 3:
        raise TransformError(f"{name} braucht drei Werte.")
    result = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int | float):
            raise TransformError(f"{name} muss Zahlen enthalten.")
        if not math.isfinite(item):
            raise TransformError(f"{name} muss endlich sein.")
        result.append(float(item))
    return tuple(result)  # type: ignore[return-value]


@dataclass(frozen=True)
class CameraTransform:
    """Lage einer Kamera im Raum ab ``valid_from``."""

    camera: str
    position: Vector
    orientation: Vector = (0.0, 0.0, 0.0)  # Gieren, Nicken, Rollen in Grad
    valid_from: datetime = BEGINNING

    def __post_init__(self) -> None:
        if not isinstance(self.camera, str) or not self.camera.strip():
            raise TransformError("camera muss ein nicht leerer Text sein.")
        object.__setattr__(self, "position", _vector(self.position, "position"))
        object.__setattr__(
            self, "orientation", _vector(self.orientation, "orientation")
        )
        object.__setattr__(self, "valid_from", _time(self.valid_from))
        yaw, pitch, roll = (math.radians(v) for v in self.orientation)
        # Körper → Raum: erst Rollen um x, dann Nicken um y, dann Gieren um z.
        body_to_room = _matmul(_rot_z(yaw), _matmul(_rot_y(pitch), _rot_x(roll)))
        object.__setattr__(self, "_rotation", _matmul(body_to_room, OPTICAL_TO_BODY))

    @property
    def rotation(self) -> Matrix:
        """Drehmatrix Kamera (optisch) → Raum."""
        return self._rotation  # type: ignore[attr-defined]

    def to_room(self, point: Vector) -> Vector:
        """Punkt in Kamerakoordinaten → Raumkoordinaten."""
        rotated = _apply(self.rotation, _vector(point, "point"))
        return tuple(r + t for r, t in zip(rotated, self.position, strict=True))  # type: ignore[return-value]

    def to_camera(self, point: Vector) -> Vector:
        """Punkt in Raumkoordinaten → Kamerakoordinaten."""
        shifted = tuple(
            p - t for p, t in zip(_vector(point, "point"), self.position, strict=True)
        )
        return _apply(_transpose(self.rotation), shifted)  # type: ignore[arg-type]

    def view_direction(self) -> Vector:
        """Blickrichtung (Einheitsvektor) im Raum."""
        return _apply(self.rotation, (0.0, 0.0, 1.0))

    def to_dict(self) -> dict[str, Any]:
        return {
            "camera": self.camera,
            "position": list(self.position),
            "orientation": list(self.orientation),
            "valid_from": self.valid_from.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Any) -> CameraTransform:
        if not isinstance(data, dict):
            raise TransformError("Lage muss ein Objekt sein.")
        try:
            return cls(
                camera=data["camera"],
                position=data["position"],
                orientation=data.get("orientation", (0.0, 0.0, 0.0)),
                valid_from=data.get("valid_from"),
            )
        except KeyError as error:
            raise TransformError(f"Lage unvollständig: {error}") from error


class TransformStore:
    """Verlauf der Kameralagen; Abfrage zum Aufnahmezeitpunkt.

    Kameras werden über ihre volle Kennung geführt, z. B. ``tower/kinect0``
    (Knoten/Kamera), damit gleiche Kamerakennungen auf zwei Geräten nicht
    verwechselt werden.
    """

    def __init__(self, transforms: Iterable[CameraTransform] = ()):
        self._history: dict[str, list[CameraTransform]] = {}
        for transform in transforms:
            self.add(transform)

    def add(self, transform: CameraTransform) -> bool:
        """Fügt eine Lage hinzu; gleiche Lage zum selben Zeitpunkt wird
        ersetzt. Gibt ``True`` zurück, wenn sich etwas geändert hat."""
        history = self._history.setdefault(transform.camera, [])
        times = [item.valid_from for item in history]
        index = bisect.bisect_left(times, transform.valid_from)
        if index < len(history) and history[index].valid_from == transform.valid_from:
            if history[index] == transform:
                return False
            history[index] = transform
        else:
            history.insert(index, transform)
        log.info(
            "Kameralage %s ab %s: Position %s, Ausrichtung %s",
            transform.camera,
            transform.valid_from.isoformat(),
            transform.position,
            transform.orientation,
        )
        return True

    def cameras(self) -> list[str]:
        return sorted(self._history)

    def history(self, camera: str) -> list[CameraTransform]:
        return list(self._history.get(camera, []))

    def lookup(self, camera: str, at: str | datetime | None = None) -> CameraTransform:
        """Lage von ``camera`` zum Zeitpunkt ``at`` (ohne = jüngste)."""
        history = self._history.get(camera)
        if not history:
            raise TransformError(f"Keine Lage für Kamera {camera!r} bekannt.")
        if at is None:
            return history[-1]
        moment = _time(at)
        times = [item.valid_from for item in history]
        index = bisect.bisect_right(times, moment) - 1
        if index < 0:
            raise TransformError(
                f"Lage von {camera!r} erst ab {times[0].isoformat()} bekannt, "
                f"angefragt {moment.isoformat()}."
            )
        return history[index]

    def find(self, camera: str, at: str | datetime | None = None):
        """Wie ``lookup``, aber ``None`` statt Fehler."""
        try:
            return self.lookup(camera, at)
        except TransformError:
            return None

    # -- Datei ---------------------------------------------------------------

    def save(self, path: Path) -> None:
        data = {
            "format": FORMAT_VERSION,
            "transforms": [
                item.to_dict()
                for camera in self.cameras()
                for item in self.history(camera)
            ],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> TransformStore:
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError) as error:
            raise TransformError(f"{path}: nicht lesbar: {error}") from error
        if not isinstance(data, dict) or data.get("format") != FORMAT_VERSION:
            raise TransformError(f"{path}: unbekanntes Format")
        items = data.get("transforms", [])
        if not isinstance(items, list):
            raise TransformError(f"{path}: transforms muss eine Liste sein")
        return cls(CameraTransform.from_dict(item) for item in items)
