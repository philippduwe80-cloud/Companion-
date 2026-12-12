"""Zustand des Dashboards aus den Zeilen des Server-Feeds (M1.6).

Nur Standardbibliothek, damit der Zustand ohne FastAPI testbar ist. Das
Format der Zeilen steht in ``feed.py`` und docs/API.md §4.

Alter von Werten (``age_s``) wird mit der Uhr dieses Prozesses gemessen, ab
Empfang. So stören abweichende Uhren der Handys oder des Browsers nicht.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable
from typing import Any

log = logging.getLogger("companion.dashboard.state")

# Betriebsmeldungen, die als Liste "Letzte Meldungen" erscheinen.
NOTICE_EVENTS = {
    "system.startup",
    "worker.connected",
    "worker.disconnected",
    "module.failed",
    "voice.recovered",
}
POSE_RATE_WINDOW_S = 5.0


def _round(value: Any, digits: int = 3) -> Any:
    return round(value, digits) if isinstance(value, int | float) else None


class DashboardState:
    """Fasst Momentaufnahmen und Ereignisse zum Bild für die Seite zusammen."""

    def __init__(
        self,
        transcripts: int = 20,
        notices: int = 20,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.clock = clock
        self.version = 0
        self.node: str | None = None
        self.feed_connected = False
        # Schaltknöpfe nur, wenn der Server es erlaubt (Token gesetzt, M1.7).
        self.controls = False
        self.privacy: dict[str, Any] = {}
        self.last_message: float | None = None
        self.lines = 0
        self.invalid = 0
        self.snapshot: dict[str, Any] = {}
        self.snapshot_at: float | None = None
        self.sensors: dict[str, dict[str, Any]] = {}
        self.level: dict[str, Any] | None = None
        self.vad: dict[str, Any] | None = None
        self.transcripts: deque[dict[str, Any]] = deque(maxlen=transcripts)
        self.persons: dict[str, Any] | None = None
        self.pose: dict[str, Any] | None = None
        self._pose_times: deque[float] = deque()
        self.notices: deque[dict[str, Any]] = deque(maxlen=notices)

    # -- Eingang -------------------------------------------------------------

    def set_connected(self, connected: bool) -> None:
        if connected != self.feed_connected:
            self.feed_connected = connected
            self.version += 1

    def apply(self, message: Any) -> bool:
        """Übernimmt eine Zeile; ``False`` bei unbekanntem oder ungültigem Inhalt."""
        self.lines += 1
        try:
            kind = message["type"]
            if kind == "hello":
                self.node = str(message.get("node") or "")
                self.controls = bool(message.get("controls"))
                self.set_connected(True)
            elif kind == "snapshot":
                self._apply_snapshot(message)
            elif kind == "event":
                if not self._apply_event(
                    message["name"], message.get("source"), message["payload"]
                ):
                    return False
            else:
                raise KeyError(kind)
        except (KeyError, TypeError, ValueError) as error:
            self.invalid += 1
            log.debug("Zeile verworfen (%r): %.200r", error, message)
            return False
        self.last_message = self.clock()
        self.version += 1
        return True

    def _apply_snapshot(self, message: dict[str, Any]) -> None:
        workers = message.get("workers", {})
        modules = message.get("modules", {})
        if not isinstance(workers, dict) or not isinstance(modules, dict):
            raise TypeError("workers/modules müssen Objekte sein")
        self.snapshot = {
            "node": message.get("node") or self.node,
            "workers": workers,
            "modules": modules,
            "bus_dropped": message.get("bus_dropped", 0),
        }
        privacy = message.get("privacy")
        if isinstance(privacy, dict):
            self._set_privacy(privacy)
        self.snapshot_at = self.clock()

    def _apply_event(self, name: str, source: Any, data: dict[str, Any]) -> bool:
        if not isinstance(data, dict):
            raise TypeError("payload muss ein Objekt sein")
        now = self.clock()
        if name == "audio.level":
            self.level = {
                "sensor": data.get("sensor"),
                "rms_dbfs": _round(data["rms_dbfs"], 1),
                "peak_dbfs": _round(data["peak_dbfs"], 1),
                "at": now,
            }
        elif name == "audio.vad":
            self.vad = {
                "sensor": data.get("sensor"),
                "active": bool(data["active"]),
                "duration_s": _round(data.get("duration_s"), 1),
                "at": now,
            }
        elif name == "speech.transcript":
            self.transcripts.appendleft(
                {
                    "text": str(data["text"]),
                    "captured_at": data.get("captured_at"),
                    "processing_s": _round(data.get("processing_s"), 2),
                    "model": data.get("model"),
                    "sensor": data.get("sensor"),
                    "at": now,
                }
            )
        elif name == "vision.person":
            self.persons = {
                "sensor": data.get("sensor"),
                "count": int(data["count"]),
                "at": now,
            }
            if self.persons["count"] == 0:
                self.pose = None
        elif name == "vision.pose":
            self._apply_pose(data, now)
        elif name == "sensor.state":
            key = str(data.get("sensor") or source)
            self.sensors[key] = {
                "sensor_type": data.get("sensor_type"),
                "enabled": bool(data.get("enabled")),
                "recording": bool(data.get("recording")),
                "at": now,
            }
        elif name == "privacy.changed":
            self._set_privacy(data["sensors"])
            self.notices.appendleft(
                {"name": name, "source": source, "data": data, "at": now}
            )
        elif name in NOTICE_EVENTS:
            self.notices.appendleft(
                {"name": name, "source": source, "data": data, "at": now}
            )
        else:
            return False
        return True

    def _set_privacy(self, sensors: Any) -> None:
        if not isinstance(sensors, dict):
            raise TypeError("privacy muss ein Objekt sein")
        self.privacy = {
            str(name): {
                "enabled": bool(entry.get("enabled")),
                "changed_at": entry.get("changed_at"),
                "by": entry.get("by"),
            }
            for name, entry in sensors.items()
            if isinstance(entry, dict)
        }

    def apply_privacy_demo(self, sensor: str, enabled: bool) -> None:
        """Nur Demo: Schalter direkt setzen, Sensorzustand passend dazu."""
        self.privacy[sensor] = {"enabled": enabled, "changed_at": None, "by": "demo"}
        for entry in self.sensors.values():
            if entry.get("sensor_type") == sensor:
                entry.update(enabled=enabled, recording=enabled, at=self.clock())
        self.version += 1

    def _apply_pose(self, data: dict[str, Any], now: float) -> None:
        if data.get("person_index", 0) != 0:
            return  # Strichfigur nur für die erste Person
        points = [
            [_round(p["x"]), _round(p["y"]), _round(p.get("visibility", 1.0), 2)]
            for p in data["landmarks"]
        ]
        self.pose = {
            "sensor": data.get("sensor"),
            "image_width": data.get("image_width"),
            "image_height": data.get("image_height"),
            "landmarks": points,
            "position": data.get("position"),
            "position_status": data.get("position_status"),
            "at": now,
        }
        self._pose_times.append(now)

    # -- Ausgabe -------------------------------------------------------------

    def pose_rate(self) -> float:
        now = self.clock()
        while self._pose_times and now - self._pose_times[0] > POSE_RATE_WINDOW_S:
            self._pose_times.popleft()
        if len(self._pose_times) < 2:
            return 0.0
        span = max(now - self._pose_times[0], 1e-6)
        return round((len(self._pose_times) - 1) / span, 1)

    def to_dict(self) -> dict[str, Any]:
        now = self.clock()

        def aged(item: dict[str, Any] | None) -> dict[str, Any] | None:
            if item is None:
                return None
            result = {k: v for k, v in item.items() if k != "at"}
            result["age_s"] = round(now - item["at"], 1)
            return result

        def age(at: float | None) -> float | None:
            return None if at is None else round(now - at, 1)

        return {
            "version": self.version,
            "feed": {
                "connected": self.feed_connected,
                "node": self.node,
                "age_s": age(self.last_message),
                "lines": self.lines,
                "invalid": self.invalid,
            },
            "server": {**self.snapshot, "age_s": age(self.snapshot_at)},
            "controls": self.controls,
            "privacy": self.privacy,
            "sensors": {k: aged(v) for k, v in self.sensors.items()},
            "audio": {
                "level": aged(self.level),
                "vad": aged(self.vad),
                "transcripts": [aged(t) for t in self.transcripts],
            },
            "vision": {
                "persons": aged(self.persons),
                "pose": aged(self.pose),
                "pose_rate": self.pose_rate(),
            },
            "notices": [aged(n) for n in self.notices],
        }
