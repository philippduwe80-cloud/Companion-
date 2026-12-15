"""Schemata für Bilddaten: Personen und Pose (M1, siehe docs/API.md).

Bilder werden nie übertragen oder gespeichert, nur diese Auswertungen.

Koordinaten:

- ``landmarks``: Bildkoordinaten, normiert auf 0..1 (x nach rechts, y nach
  unten; Werte knapp außerhalb sind erlaubt, wenn ein Punkt am Rand liegt).
  ``z`` ist eine relative Tiefe ohne Einheit (MediaPipe).
- ``world_landmarks``: Meter, Ursprung zwischen den Hüften. Beschreibt die
  Haltung, nicht die Position im Raum.
- ``position``: Position im Kamerakoordinatensystem in Metern (x rechts,
  y unten, z nach vorn). Ohne Tiefenkamera höchstens ``assumed``. In
  Raumkoordinaten rechnet erst die Zusammenführung (``companion.spatial``)
  mit der Kameralage zum Aufnahmezeitpunkt um (``spatial.person``).

``camera`` (ab M1b.1) ist die Kamerakennung aus ``[[cameras]]`` (z. B.
``kinect0``); ``sensor`` bleibt ``<knoten>/<kamera>``. Fehlt ``camera``
(Worker im Stand M1a), gilt der Teil nach dem Schrägstrich von ``sensor``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from companion.core.sensor_schema import (
    SchemaError,
    SensorData,
    SensorPart,
    check_choice,
    check_int,
    check_number,
    check_str,
    check_timestamp,
    sensor_event,
)

# Reihenfolge der 33 Punkte wie im MediaPipe Pose Landmarker.
POSE_LANDMARK_NAMES: tuple[str, ...] = (
    "nose",
    "left_eye_inner",
    "left_eye",
    "left_eye_outer",
    "right_eye_inner",
    "right_eye",
    "right_eye_outer",
    "left_ear",
    "right_ear",
    "mouth_left",
    "mouth_right",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_pinky",
    "right_pinky",
    "left_index",
    "right_index",
    "left_thumb",
    "right_thumb",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
    "left_heel",
    "right_heel",
    "left_foot_index",
    "right_foot_index",
)
POSE_LANDMARK_COUNT = len(POSE_LANDMARK_NAMES)

# Spielraum für normierte Bildkoordinaten außerhalb des Bildes. MediaPipe
# schätzt verdeckte Punkte (z. B. Füße bei Halbkörper im Bild) teils weit
# außerhalb; erst das Zehnfache der Bildgröße gilt als unsinnig.
_IMAGE_MARGIN = 10.0

# Gewissheit einer Position (CLAUDE.md 5.2).
POSITION_STATUS = ("observed", "assumed", "unknown")
CAMERA_ROLES = ("main", "sub")
CAMERA_KINDS = ("rgb", "rgbd")


def camera_of(sensor: str, camera: str | None) -> str:
    """Kamerakennung einer Nachricht; ohne ``camera`` aus ``sensor``."""
    if camera:
        return camera
    return sensor.rsplit("/", 1)[-1]


def _check_camera(value: str | None) -> None:
    if value is not None:
        check_str(value, "camera")
        if "/" in value:
            raise SchemaError("camera darf keinen Schrägstrich enthalten.")


@dataclass(frozen=True)
class Landmark(SensorPart):
    """Ein Pose-Punkt. ``visibility`` 0..1 (wie sicher sichtbar)."""

    x: float
    y: float
    z: float
    visibility: float

    def __post_init__(self) -> None:
        for name in ("x", "y", "z"):
            check_number(getattr(self, name), name)
        check_number(self.visibility, "visibility", 0.0, 1.0)

    @classmethod
    def from_data(cls, data: Any) -> Landmark:
        if not isinstance(data, dict):
            raise SchemaError("Landmarke muss ein Objekt sein.")
        try:
            return cls(**data)
        except TypeError as error:
            raise SchemaError(f"Landmarke unvollständig: {error}") from error


def _landmarks(value: Any, field_name: str) -> tuple[Landmark, ...]:
    if not isinstance(value, list | tuple):
        raise SchemaError(f"{field_name} muss eine Liste sein.")
    if len(value) != POSE_LANDMARK_COUNT:
        raise SchemaError(
            f"{field_name} braucht {POSE_LANDMARK_COUNT} Punkte, hat {len(value)}."
        )
    return tuple(
        item if isinstance(item, Landmark) else Landmark.from_data(item)
        for item in value
    )


@sensor_event("vision.person")
@dataclass(frozen=True, kw_only=True)
class PersonPresence(SensorData):
    """Anzahl erkannter Personen; wird bei jeder Änderung gesendet."""

    count: int
    camera: str | None = None

    def validate(self) -> None:
        check_int(self.count, "count", 0)
        _check_camera(self.camera)


@sensor_event("vision.pose")
@dataclass(frozen=True, kw_only=True)
class Pose(SensorData):
    """Pose einer Person in einem Bild."""

    person_index: int
    image_width: int
    image_height: int
    landmarks: tuple[Landmark, ...]
    world_landmarks: tuple[Landmark, ...] | None = None
    position: tuple[float, float, float] | None = None
    position_status: str = "unknown"
    camera: str | None = None

    def __post_init__(self) -> None:
        # Listen aus JSON in Landmarken/Tupel wandeln, dann prüfen.
        object.__setattr__(self, "landmarks", _landmarks(self.landmarks, "landmarks"))
        if self.world_landmarks is not None:
            object.__setattr__(
                self,
                "world_landmarks",
                _landmarks(self.world_landmarks, "world_landmarks"),
            )
        if isinstance(self.position, list):
            object.__setattr__(self, "position", tuple(self.position))
        super().__post_init__()

    def validate(self) -> None:
        _check_camera(self.camera)
        check_int(self.person_index, "person_index", 0)
        check_int(self.image_width, "image_width", 1)
        check_int(self.image_height, "image_height", 1)
        for point in self.landmarks:
            for value, name in ((point.x, "x"), (point.y, "y")):
                if not -_IMAGE_MARGIN <= value <= 1.0 + _IMAGE_MARGIN:
                    raise SchemaError(f"landmarks.{name} weit außerhalb des Bildes.")
        check_choice(self.position_status, "position_status", POSITION_STATUS)
        if self.position is None:
            if self.position_status != "unknown":
                raise SchemaError("Ohne position muss position_status unknown sein.")
        else:
            if not isinstance(self.position, tuple) or len(self.position) != 3:
                raise SchemaError("position braucht drei Werte [x, y, z].")
            for value in self.position:
                check_number(value, "position")
            if self.position_status == "unknown":
                raise SchemaError("position_status unknown passt nicht zu position.")

    def landmark(self, name: str) -> Landmark:
        """Punkt nach Name, z. B. ``pose.landmark("nose")``."""
        return self.landmarks[POSE_LANDMARK_NAMES.index(name)]


@sensor_event("camera.info")
@dataclass(frozen=True, kw_only=True)
class CameraInfo(SensorData):
    """Beschreibung einer Kamera (M1b.1): Rolle, Art, Bildwinkel, Lage.

    Ein Worker sendet sie nach jeder Anmeldung je Kamera, damit der Server
    die Lage kennt. ``transform`` ist ``{"position": [x, y, z],
    "orientation": [gieren, nicken, rollen], "valid_from": ISO}`` in
    Raumkoordinaten (``companion.spatial.transform``) oder ``None``, wenn
    die Kamera noch nicht eingemessen ist. ``fov_*`` 0 = unbekannt.
    """

    camera: str
    role: str
    kind: str
    fov_h_deg: float = 0.0
    fov_v_deg: float = 0.0
    transform: dict[str, Any] | None = None

    def validate(self) -> None:
        _check_camera(self.camera)
        check_choice(self.role, "role", CAMERA_ROLES)
        check_choice(self.kind, "kind", CAMERA_KINDS)
        check_number(self.fov_h_deg, "fov_h_deg", 0.0, 179.9)
        check_number(self.fov_v_deg, "fov_v_deg", 0.0, 179.9)
        if self.transform is None:
            return
        if not isinstance(self.transform, dict):
            raise SchemaError("transform muss ein Objekt sein.")
        unknown = set(self.transform) - {"position", "orientation", "valid_from"}
        if unknown:
            raise SchemaError(f"transform: unbekannte Felder {sorted(unknown)}")
        for key in ("position", "orientation"):
            value = self.transform.get(key)
            if not isinstance(value, list | tuple) or len(value) != 3:
                raise SchemaError(f"transform.{key} braucht drei Zahlen.")
            for item in value:
                check_number(item, f"transform.{key}")
        check_timestamp(self.transform.get("valid_from"), "transform.valid_from")
