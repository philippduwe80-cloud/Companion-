"""Datenschutz-Schalter für Kamera und Mikrofon (M1.7, D15).

Bausteine, nur Standardbibliothek:

- ``SensorSwitch``: Schalter eines Sensortyps im laufenden Prozess. Dienste
  warten darauf (``wait_for``), statt den Zustand abzufragen.
- ``PrivacyStore``: Zustand als JSON-Datei (``runtime/privacy.json``), damit
  ein ausgeschalteter Sensor nach einem Neustart aus bleibt. Ist die Datei
  unlesbar, gelten alle Sensoren als **aus** (sicherer Zustand).

Dateiformat::

    {"schema_version": 1,
     "sensors": {"camera": {"enabled": false, "changed_at": "…", "by": "cli"},
                 "microphone": {"enabled": true, "changed_at": "…", "by": "…"}}}
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from companion.core.events import utc_now

log = logging.getLogger(__name__)

SENSOR_TYPES = ("camera", "microphone")
STORE_VERSION = 1
DEFAULT_FILE = "runtime/privacy.json"


class PrivacyError(ValueError):
    """Ungültiger Sensortyp oder Schaltwert."""


def check_sensor(sensor: Any) -> str:
    if sensor not in SENSOR_TYPES:
        raise PrivacyError(
            f"Unbekannter Sensor {sensor!r}, erlaubt: {', '.join(SENSOR_TYPES)}"
        )
    return sensor


def parse_states(data: Any) -> dict[str, bool]:
    """Prüft ``{"camera": bool, …}``; unbekannte Sensoren sind ein Fehler."""
    if not isinstance(data, dict):
        raise PrivacyError("Schaltzustand muss ein Objekt sein.")
    states: dict[str, bool] = {}
    for sensor, enabled in data.items():
        check_sensor(sensor)
        if not isinstance(enabled, bool):
            raise PrivacyError(f"{sensor}: an/aus muss true oder false sein.")
        states[sensor] = enabled
    return states


class SensorSwitch:
    """An/aus eines Sensortyps; ``set`` nur aus der Ereignisschleife aufrufen."""

    def __init__(self, sensor: str, enabled: bool = True):
        self.sensor = check_sensor(sensor)
        self._on = asyncio.Event()
        self._off = asyncio.Event()
        self._apply(enabled)

    @property
    def enabled(self) -> bool:
        return self._on.is_set()

    def _apply(self, enabled: bool) -> None:
        if enabled:
            self._off.clear()
            self._on.set()
        else:
            self._on.clear()
            self._off.set()

    def set(self, enabled: bool) -> bool:
        """Schaltet; ``True``, wenn sich der Zustand geändert hat."""
        changed = enabled != self.enabled
        self._apply(enabled)
        return changed

    async def wait_for(
        self, enabled: bool, stop_event: asyncio.Event | None = None
    ) -> bool:
        """Wartet auf den Zustand; ``False``, wenn vorher ``stop_event`` kam."""
        target = self._on if enabled else self._off
        if stop_event is None:
            await target.wait()
            return True
        waiter = asyncio.create_task(target.wait())
        stopper = asyncio.create_task(stop_event.wait())
        try:
            await asyncio.wait({waiter, stopper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waiter.cancel()
            stopper.cancel()
            await asyncio.gather(waiter, stopper, return_exceptions=True)
        return target.is_set()


@dataclass
class SwitchRecord:
    enabled: bool
    changed_at: str | None = None
    by: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "changed_at": self.changed_at, "by": self.by}


class PrivacyStore:
    """Liest und schreibt ``privacy.json`` (atomar über eine Zwischendatei)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def mtime(self) -> int | None:
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return None

    def load(self) -> dict[str, SwitchRecord]:
        """Fehlt die Datei: alles an. Ist sie kaputt: alles aus (sicher)."""
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {s: SwitchRecord(True) for s in SENSOR_TYPES}
        except OSError as error:
            log.error("%s nicht lesbar (%s): Kamera und Mikrofon aus", self.path, error)
            return self._all_off("unlesbar")
        try:
            data = json.loads(raw)
            sensors = data["sensors"]
            if not isinstance(sensors, dict):
                raise TypeError("sensors")
            records = {}
            for sensor in SENSOR_TYPES:
                entry = sensors.get(sensor, {"enabled": True})
                enabled = entry["enabled"]
                if not isinstance(enabled, bool):
                    raise TypeError(sensor)
                records[sensor] = SwitchRecord(
                    enabled, entry.get("changed_at"), entry.get("by")
                )
            return records
        except (ValueError, KeyError, TypeError) as error:
            log.error(
                "%s ungültig (%r): Kamera und Mikrofon bleiben aus, bis wieder "
                "geschaltet wird",
                self.path,
                error,
            )
            return self._all_off("ungültig")

    def _all_off(self, reason: str) -> dict[str, SwitchRecord]:
        return {s: SwitchRecord(False, None, f"datei {reason}") for s in SENSOR_TYPES}

    def save(self, records: dict[str, SwitchRecord]) -> None:
        data = {
            "schema_version": STORE_VERSION,
            "sensors": {s: records[s].to_dict() for s in SENSOR_TYPES if s in records},
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
        finally:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()

    def update(self, states: dict[str, bool], by: str) -> dict[str, SwitchRecord]:
        """Setzt einzelne Sensoren, schreibt die Datei, gibt den Gesamtstand."""
        records = self.load()
        now = utc_now()
        for sensor, enabled in parse_states(states).items():
            current = records[sensor]
            if current.enabled != enabled or current.changed_at is None:
                records[sensor] = SwitchRecord(enabled, now, by)
        self.save(records)
        return records


def states_of(records: dict[str, SwitchRecord]) -> dict[str, bool]:
    return {sensor: record.enabled for sensor, record in records.items()}
