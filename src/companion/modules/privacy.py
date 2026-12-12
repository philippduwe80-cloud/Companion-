"""Datenschutz-Schalter im Server (M1.7, D15).

Der Server führt den Schaltzustand für alle Knoten. Quellen einer Änderung:

- Befehl ``companion privacy …`` in Termux: schreibt ``runtime/privacy.json``;
  dieses Modul prüft die Datei jede ``poll_interval`` Sekunden.
- Dashboard (nur mit Token): ``request`` über die Dashboard-Brücke.

Jede Änderung schaltet die Schalter im Server (Mikrofon), wird an alle
verbundenen Worker als Aufgabe ``privacy.set`` geschickt (Kamera auf nord2-02)
und als ``privacy.changed`` auf dem Bus gemeldet. Neu verbundene Worker
bekommen den Stand sofort.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

from companion.core.events import Event
from companion.core.module import CompanionModule
from companion.core.privacy import (
    PrivacyError,
    PrivacyStore,
    SensorSwitch,
    SwitchRecord,
    check_sensor,
    states_of,
)

# Schickt den Gesamtstand an einen Worker (``None`` = an alle verbundenen).
Push = Callable[[dict[str, bool], str | None], Awaitable[None]]

CHANGED_EVENT = "privacy.changed"


class PrivacyModule(CompanionModule):
    def __init__(
        self,
        bus,
        store: PrivacyStore,
        switches: dict[str, SensorSwitch],
        push: Push,
        source: str,
        poll_interval: float = 1.0,
    ):
        super().__init__("privacy", bus)
        self.store = store
        self.switches = switches
        self.push = push
        self.source = source
        self.poll_interval = poll_interval
        self.records: dict[str, SwitchRecord] = store.load()
        self._mtime = store.mtime()
        self._lock = asyncio.Lock()
        for sensor, switch in switches.items():
            switch.set(self.records[sensor].enabled)

    # -- Schnittstelle -----------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        return {sensor: record.to_dict() for sensor, record in self.records.items()}

    async def request(self, sensor: str, enabled: bool, by: str) -> None:
        """Schaltet einen Sensor (z. B. aus dem Dashboard)."""
        check_sensor(sensor)
        if not isinstance(enabled, bool):
            raise PrivacyError("enabled muss true oder false sein.")
        async with self._lock:
            records = await asyncio.to_thread(self.store.update, {sensor: enabled}, by)
            self._mtime = self.store.mtime()
            await self._apply(records)

    # -- Ablauf ------------------------------------------------------------------

    async def run(self) -> None:
        queue = self.bus.subscribe("worker.connected")
        try:
            await self._publish(by="start")
            while not self.stop_event.is_set():
                event = None
                with contextlib.suppress(TimeoutError):
                    event = await asyncio.wait_for(queue.get(), self.poll_interval)
                if event is not None:
                    node_id = event.payload.get("node_id")
                    if isinstance(node_id, str):
                        await self._push(node_id)
                await self._check_file()
        finally:
            self.bus.unsubscribe("worker.connected", queue)

    async def _check_file(self) -> None:
        mtime = self.store.mtime()
        if mtime == self._mtime:
            return
        async with self._lock:
            self._mtime = mtime
            records = await asyncio.to_thread(self.store.load)
            if states_of(records) != states_of(self.records):
                self.log.info("privacy.json geändert: %s", states_of(records))
            await self._apply(records)

    async def _apply(self, records: dict[str, SwitchRecord]) -> None:
        changed = states_of(records) != states_of(self.records)
        self.records = records
        for sensor, switch in self.switches.items():
            if switch.set(records[sensor].enabled):
                self.log.warning(
                    "%s %s (durch %s)",
                    sensor,
                    "eingeschaltet" if records[sensor].enabled else "ausgeschaltet",
                    records[sensor].by,
                )
        if changed:
            await self._push(None)
            await self._publish(by=None)

    async def _push(self, node_id: str | None) -> None:
        try:
            await self.push(states_of(self.records), node_id)
        except Exception as error:  # Worker nicht erreichbar: beim Verbinden neu
            self.log.warning("Schaltzustand nicht zugestellt (%s): %s", node_id, error)

    async def _publish(self, by: str | None) -> None:
        payload: dict[str, Any] = {"sensors": self.snapshot()}
        if by:
            payload["reason"] = by
        await self.bus.publish(
            Event(source=self.source, name=CHANGED_EVENT, payload=payload)
        )
