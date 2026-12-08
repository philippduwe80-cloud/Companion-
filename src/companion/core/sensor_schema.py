"""Gemeinsames Schema für Sensordaten (M1).

Sensordaten reisen als Worker-``event`` (Protokoll v1, docs/API.md). Der Name
des Ereignisses wählt das Schema, ``data`` enthält die Felder. Jede
Sensornachricht hat mindestens:

- ``sensor``: Kennung des Sensors, z. B. ``nord2-02/camera0``
- ``captured_at``: Aufnahmezeitpunkt (ISO 8601 mit Zeitzone), nicht Sendezeit
- ``schema``: Version des Sensorschemas (``SENSOR_SCHEMA_VERSION``)

Die Hülle der Protokollnachricht liefert zusätzlich Quelle, Sendezeit,
Protokollversion und optional die Konfidenz.

Konkrete Schemata stehen in ``companion.perception.schema`` (Bild) und
``companion.voice.schema`` (Audio/Sprache); sie melden sich mit
``@sensor_event`` an. ``parse_sensor_event`` lädt beide Module bei Bedarf.
"""

from __future__ import annotations

import importlib
import math
from dataclasses import dataclass, fields
from datetime import datetime
from typing import Any, ClassVar

from companion.core.events import utc_now

SENSOR_SCHEMA_VERSION = 1

# Module, die Sensorschemata registrieren (werden bei Bedarf importiert).
SCHEMA_MODULES = ("companion.perception.schema", "companion.voice.schema")

_REGISTRY: dict[str, type[SensorData]] = {}
_modules_loaded = False


class SchemaError(ValueError):
    """Sensordaten passen nicht zum Schema."""


def sensor_event(name: str):
    """Klassen-Dekorator: meldet ein Schema unter einem Ereignisnamen an."""

    def decorate(cls: type[SensorData]) -> type[SensorData]:
        if name in _REGISTRY and _REGISTRY[name] is not cls:
            raise ValueError(f"Sensorereignis {name!r} ist bereits registriert.")
        cls.EVENT_NAME = name
        _REGISTRY[name] = cls
        return cls

    return decorate


def _load_modules() -> None:
    global _modules_loaded
    if not _modules_loaded:
        for module in SCHEMA_MODULES:
            importlib.import_module(module)
        _modules_loaded = True


def sensor_event_names() -> list[str]:
    """Alle bekannten Sensorereignisse, sortiert."""
    _load_modules()
    return sorted(_REGISTRY)


def is_sensor_event(name: str) -> bool:
    _load_modules()
    return name in _REGISTRY


def parse_sensor_event(name: str, data: dict[str, Any]) -> SensorData:
    """Prüft ``data`` gegen das Schema von ``name``; wirft ``SchemaError``."""
    _load_modules()
    cls = _REGISTRY.get(name)
    if cls is None:
        raise SchemaError(f"Unbekanntes Sensorereignis: {name}")
    return cls.from_data(data)


# --- Prüfhilfen -----------------------------------------------------------


def check_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SchemaError(f"{field_name} muss ein nicht leerer Text sein.")
    return value


def check_number(
    value: Any,
    field_name: str,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SchemaError(f"{field_name} muss eine Zahl sein.")
    if not math.isfinite(value):
        raise SchemaError(f"{field_name} muss endlich sein.")
    if minimum is not None and value < minimum:
        raise SchemaError(f"{field_name} muss >= {minimum} sein.")
    if maximum is not None and value > maximum:
        raise SchemaError(f"{field_name} muss <= {maximum} sein.")
    return float(value)


def check_int(value: Any, field_name: str, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SchemaError(f"{field_name} muss eine ganze Zahl sein.")
    if minimum is not None and value < minimum:
        raise SchemaError(f"{field_name} muss >= {minimum} sein.")
    return value


def check_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise SchemaError(f"{field_name} muss true oder false sein.")
    return value


def check_timestamp(value: Any, field_name: str) -> str:
    check_str(value, field_name)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise SchemaError(f"{field_name} ist kein ISO-8601-Zeitpunkt.") from error
    if parsed.tzinfo is None:
        raise SchemaError(f"{field_name} braucht eine Zeitzone.")
    return value


def check_choice(value: Any, field_name: str, choices: tuple[str, ...]) -> str:
    if value not in choices:
        raise SchemaError(f"{field_name} muss einer von {', '.join(choices)} sein.")
    return value


# --- Basisklasse ----------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class SensorData:
    """Basis aller Sensordaten. Unterklassen prüfen in ``validate``."""

    EVENT_NAME: ClassVar[str] = ""

    sensor: str
    captured_at: str
    schema: int = SENSOR_SCHEMA_VERSION

    def __post_init__(self) -> None:
        check_str(self.sensor, "sensor")
        check_timestamp(self.captured_at, "captured_at")
        if self.schema != SENSOR_SCHEMA_VERSION:
            raise SchemaError(
                f"Nicht unterstützte Sensorschema-Version {self.schema!r} "
                f"(erwartet {SENSOR_SCHEMA_VERSION})"
            )
        self.validate()

    def validate(self) -> None:
        """Feldprüfung der Unterklasse; wirft ``SchemaError``."""

    def to_data(self) -> dict[str, Any]:
        """Wandelt in das ``data``-Objekt eines Worker-``event``."""
        return {f.name: _to_plain(getattr(self, f.name)) for f in fields(self)}

    @classmethod
    def from_data(cls, data: dict[str, Any]) -> SensorData:
        if not isinstance(data, dict):
            raise SchemaError("data muss ein Objekt sein.")
        known = {f.name for f in fields(cls)}
        unknown = sorted(set(data) - known)
        if unknown:
            raise SchemaError(f"Unbekannte Felder: {', '.join(unknown)}")
        try:
            return cls(**cls.convert(data))
        except TypeError as error:
            raise SchemaError(f"Felder fehlen oder falsch: {error}") from error

    @classmethod
    def convert(cls, data: dict[str, Any]) -> dict[str, Any]:
        """Wandelt verschachtelte Felder in Objekte (in Unterklassen)."""
        return dict(data)

    @classmethod
    def now(cls, **kwargs: Any) -> SensorData:
        """Erzeugt Daten mit ``captured_at`` = jetzt."""
        kwargs.setdefault("captured_at", utc_now())
        return cls(**kwargs)


def _to_plain(value: Any) -> Any:
    if isinstance(value, SensorData | SensorPart):
        return value.to_data()
    if isinstance(value, tuple | list):
        return [_to_plain(item) for item in value]
    return value


@dataclass(frozen=True)
class SensorPart:
    """Basis für verschachtelte Teile (z. B. einzelne Landmarke)."""

    def to_data(self) -> dict[str, Any]:
        return {f.name: _to_plain(getattr(self, f.name)) for f in fields(self)}


@sensor_event("sensor.state")
@dataclass(frozen=True, kw_only=True)
class SensorState(SensorData):
    """Zustand eines Sensors: eingeschaltet und ob gerade aufgenommen wird."""

    sensor_type: str
    enabled: bool
    recording: bool

    SENSOR_TYPES: ClassVar[tuple[str, ...]] = ("camera", "microphone", "depth")

    def validate(self) -> None:
        check_choice(self.sensor_type, "sensor_type", self.SENSOR_TYPES)
        check_bool(self.enabled, "enabled")
        check_bool(self.recording, "recording")
        if self.recording and not self.enabled:
            raise SchemaError("recording ist nur bei enabled=true möglich.")
