"""Datenschutz-Schalter im Worker (M1.7, D15).

- ``WorkerPrivacy`` nimmt die Aufgabe ``privacy.set`` vom Server an, merkt
  sich den Stand in ``runtime/privacy.json`` (damit die Kamera auch ohne
  Server und nach einem Neustart aus bleibt) und schaltet die Schalter.
- ``SwitchedBridge`` lässt einen Sensor-Teilprozess (Bild-Dienst, D12) nur
  laufen, solange sein Schalter an ist. Beim Ausschalten wird der Prozess
  beendet und ``sensor.state`` mit ``enabled=false`` gemeldet.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from companion.core.privacy import (
    PrivacyStore,
    SensorSwitch,
    parse_states,
    states_of,
)
from companion.core.sensor_schema import SensorState
from companion.device.bridge import ProcessEventBridge

log = logging.getLogger(__name__)

Report = Callable[[], Awaitable[None]]


class WorkerPrivacy:
    def __init__(self, store: PrivacyStore, switches: dict[str, SensorSwitch]):
        self.store = store
        self.switches = switches
        # Meldet einen ausgeschalteten Sensor erneut (z. B. nach Server-Neustart).
        self.reporters: dict[str, Report] = {}
        records = store.load()
        for sensor, switch in switches.items():
            switch.set(records[sensor].enabled)

    async def handle(self, parameters: dict[str, Any]) -> dict[str, Any]:
        """Aufgabe ``privacy.set``: ``{"sensors": {"camera": false, …}}``."""
        states = parse_states(parameters.get("sensors"))
        records = await asyncio.to_thread(self.store.update, states, "server")
        for sensor, switch in self.switches.items():
            if switch.set(records[sensor].enabled):
                log.warning(
                    "%s per Datenschutz-Schalter %s",
                    sensor,
                    "eingeschaltet" if switch.enabled else "ausgeschaltet",
                )
            reporter = self.reporters.get(sensor)
            if reporter is not None and not switch.enabled:
                await reporter()
        return {"applied": states_of(records)}


class SwitchedBridge:
    def __init__(
        self,
        bridge: ProcessEventBridge,
        switch: SensorSwitch,
        sensor: str,
        send: Callable[[str, dict[str, Any]], Awaitable[None]],
    ):
        self.bridge = bridge
        self.switch = switch
        self.sensor = sensor
        self.send = send
        self.stop_event = asyncio.Event()

    def stop(self) -> None:
        self.stop_event.set()
        self.bridge.stop()

    async def run(self) -> None:
        while not self.stop_event.is_set():
            if not self.switch.enabled:
                await self.report_off()
                log.info("%s aus, warte auf Einschalten", self.sensor)
                await self.switch.wait_for(True, self.stop_event)
                continue
            self.bridge.stop_event.clear()
            job = asyncio.create_task(self.bridge.run())
            off = asyncio.create_task(self.switch.wait_for(False, self.stop_event))
            try:
                await asyncio.wait({job, off}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                self.bridge.stop()
                off.cancel()
                await asyncio.gather(off, return_exceptions=True)
                await job
            if not self.switch.enabled:
                log.warning("%s per Datenschutz-Schalter ausgeschaltet", self.sensor)

    async def report_off(self) -> None:
        """Meldet ``sensor.state`` aus; ohne Verbindung wird es verworfen."""
        state = SensorState.now(
            sensor=self.sensor,
            sensor_type=self.switch.sensor,
            enabled=False,
            recording=False,
        )
        try:
            await self.send(SensorState.EVENT_NAME, state.to_data())
        except ConnectionError:
            log.debug("%s: Zustand nicht gemeldet, keine Verbindung", self.sensor)
