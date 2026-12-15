"""Uhrzeitabgleich zwischen den Geräten (M1b.1).

Die Geräte stellen ihre Uhr selbst (Android: Netzzeit, Ubuntu: NTP); Companion
stellt keine Uhr. Es misst nur den Versatz jedes Workers zum Server und
warnt, wenn er zu groß wird. Das ist die Voraussetzung, um später Bilder
mehrerer Kameras zeitlich zusammenzuführen.

Messung wie bei NTP über die vorhandenen Heartbeats (docs/API.md §1):

- ``t0``: Worker sendet ``heartbeat`` (Zeitstempel der Hülle, Worker-Uhr)
- ``t1``: Server empfängt ihn (``heartbeat_ack.payload.received_at``)
- ``t2``: Server sendet ``heartbeat_ack`` (Zeitstempel der Hülle)
- ``t3``: Worker empfängt die Antwort (Worker-Uhr)

Versatz ``offset_s = Worker-Uhr − Server-Uhr = ((t0 − t1) + (t3 − t2)) / 2``,
Laufzeit ``rtt_s = (t3 − t0) − (t2 − t1)``. Der Fehler der Schätzung ist
höchstens ``rtt_s / 2``; deshalb zählt die Probe mit der kürzesten Laufzeit
der letzten ``window`` Messungen.

Ein Zeitpunkt des Workers in Server-Zeit ist ``t_worker − offset_s``.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

DEFAULT_WINDOW = 8


class ClockError(ValueError):
    """Zeitstempel fehlen oder sind ungültig."""


def parse_time(value: str) -> datetime:
    """ISO-8601-Zeitpunkt mit Zeitzone → ``datetime``; wirft ``ClockError``."""
    if not isinstance(value, str):
        raise ClockError(f"Zeitpunkt muss Text sein, erhalten {value!r}")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ClockError(f"Kein ISO-8601-Zeitpunkt: {value!r}") from error
    if parsed.tzinfo is None:
        raise ClockError(f"Zeitpunkt ohne Zeitzone: {value!r}")
    return parsed


@dataclass(frozen=True)
class ClockSample:
    offset_s: float
    rtt_s: float


def clock_sample(t0: datetime, t1: datetime, t2: datetime, t3: datetime) -> ClockSample:
    """Eine Messung aus den vier Zeitpunkten (siehe Moduldoku)."""
    offset = ((t0 - t1) + (t3 - t2)) / 2
    rtt = (t3 - t0) - (t2 - t1)
    return ClockSample(offset.total_seconds(), max(rtt.total_seconds(), 0.0))


class ClockEstimator:
    """Hält die letzten Messungen; Schätzung = Probe mit kürzester Laufzeit."""

    def __init__(self, window: int = DEFAULT_WINDOW):
        if window < 1:
            raise ValueError("window muss >= 1 sein")
        self.samples: deque[ClockSample] = deque(maxlen=window)

    def add(self, sample: ClockSample) -> None:
        self.samples.append(sample)

    def best(self) -> ClockSample | None:
        if not self.samples:
            return None
        return min(self.samples, key=lambda sample: sample.rtt_s)

    def report(self) -> dict[str, float | int] | None:
        """Für den nächsten Heartbeat (``payload.clock``)."""
        best = self.best()
        if best is None:
            return None
        return {
            "offset_s": round(best.offset_s, 6),
            "rtt_s": round(best.rtt_s, 6),
            "samples": len(self.samples),
        }


def to_server_time(timestamp: str, offset_s: float) -> str:
    """Zeitpunkt eines Workers in Server-Zeit umrechnen."""
    return (parse_time(timestamp) - timedelta(seconds=offset_s)).isoformat()


class ClockMonitor:
    """Prüft auf dem Server die gemeldeten Versätze gegen eine Grenze.

    ``update`` gibt ``True`` zurück, wenn sich der Zustand (in Ordnung /
    zu groß) eines Knotens ändert; dann soll der Aufrufer ``clock.offset``
    melden. So wird nicht bei jedem Heartbeat gewarnt.
    """

    def __init__(self, max_offset_s: float):
        if max_offset_s <= 0:
            raise ValueError("max_offset_s muss > 0 sein")
        self.max_offset_s = max_offset_s
        self.states: dict[str, dict[str, float | int | bool]] = {}

    def update(self, node_id: str, report: dict) -> bool:
        offset = report.get("offset_s")
        rtt = report.get("rtt_s", 0.0)
        for value, name in ((offset, "offset_s"), (rtt, "rtt_s")):
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ClockError(f"clock.{name} muss eine Zahl sein")
        ok = abs(offset) <= self.max_offset_s
        previous = self.states.get(node_id)
        self.states[node_id] = {
            "offset_s": float(offset),
            "rtt_s": float(rtt),
            "ok": ok,
        }
        changed = previous is None or previous["ok"] != ok
        if changed and not ok:
            log.warning(
                "Uhr von %s weicht um %.3f s ab (Grenze %.3f s, Laufzeit %.3f s). "
                "Netzzeit/NTP auf dem Gerät prüfen.",
                node_id,
                offset,
                self.max_offset_s,
                rtt,
            )
        elif changed and previous is not None:
            log.info("Uhr von %s wieder im Rahmen (%.3f s)", node_id, offset)
        return changed

    def offset(self, node_id: str) -> float | None:
        state = self.states.get(node_id)
        return None if state is None else float(state["offset_s"])

    def forget(self, node_id: str) -> None:
        self.states.pop(node_id, None)

    def snapshot(self) -> dict[str, dict[str, float | int | bool]]:
        return {node: dict(state) for node, state in self.states.items()}
