"""Zusammenführungsstufe zwischen Erkennung und Weltmodell (M1b.1).

Server-Modul ``fusion``. Es nimmt die Erkennungen aller Kameras entgegen,
rechnet sie in Raumkoordinaten und Server-Zeit um und gibt sie weiter:

- ``camera.info`` → Kameralage im ``TransformStore`` (zeitgestempelt).
- ``vision.pose`` → ``spatial.person``: Position im Raum zur Kameralage
  beim Aufnahmezeitpunkt; ``captured_at`` in Server-Zeit (Uhrzeitversatz
  des Workers abgezogen, ``companion.core.clock``).
- ``vision.person`` → ``spatial.presence``.

Stand M1b: Strategie ``passthrough``. Jede Beobachtung wird einzeln
weitergereicht (``fused: false``), auch wenn mehrere Kameras melden. Die
eigentliche Fusion mehrerer Kameras (gleiche Person in zwei Bildern) folgt
später an dieser Stelle; die Nachrichten tragen dafür schon ``cameras``
(Liste der beteiligten Kameras) und die Rolle der Kamera.

Fehlt die Lage einer Kamera, bleibt ``position`` leer und
``position_status`` ``unknown``; die Kameraposition steht weiter in
``camera_position``. Ungültige Eingaben werden verworfen und gezählt, nie
weitergegeben (CLAUDE.md §8: fehlerhafte Sensorwerte lösen nichts aus).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from companion.core.clock import ClockError, to_server_time
from companion.core.events import Event
from companion.core.module import CompanionModule
from companion.core.sensor_schema import SchemaError, parse_sensor_event
from companion.perception.schema import CameraInfo, PersonPresence, Pose, camera_of

from .cameras import camera_key
from .transform import CameraTransform, TransformError, TransformStore

log = logging.getLogger(__name__)

INPUT_EVENTS = ("camera.info", "vision.pose", "vision.person")
STRATEGY = "passthrough"

ClockOffset = Callable[[str], float | None]


def _no_offset(_node: str) -> float | None:
    return None


class FusionModule(CompanionModule):
    def __init__(
        self,
        bus,
        source: str,
        store: TransformStore | None = None,
        clock_offset: ClockOffset = _no_offset,
    ):
        super().__init__("fusion", bus)
        self.source = source
        self.store = store or TransformStore()
        self.clock_offset = clock_offset
        self.cameras: dict[str, dict[str, Any]] = {}
        self.forwarded = 0
        self.dropped = 0
        # Abonnement im Konstruktor, damit nichts vor dem Start verloren geht.
        self.queues = {name: bus.subscribe(name) for name in INPUT_EVENTS}

    def add_camera(self, info: CameraInfo, node_id: str) -> None:
        """Kamera bekannt machen (aus ``camera.info`` oder eigener Konfig)."""
        key = camera_key(node_id, info.camera)
        self.cameras[key] = {
            "node": node_id,
            "camera": info.camera,
            "role": info.role,
            "kind": info.kind,
            "fov_h_deg": info.fov_h_deg,
            "fov_v_deg": info.fov_v_deg,
            "has_pose": info.transform is not None,
        }
        if info.transform is not None:
            self.store.add(CameraTransform.from_dict({**info.transform, "camera": key}))
        mains = [k for k, cam in self.cameras.items() if cam["role"] == "main"]
        if len(mains) > 1:
            log.warning("Mehrere Hauptkameras (role = main): %s", ", ".join(mains))
        if len(self.cameras) > 1:
            log.info(
                "%d Kameras bekannt; Strategie %s: Beobachtungen einzeln, "
                "noch keine Fusion.",
                len(self.cameras),
                STRATEGY,
            )

    async def run(self):
        getters = {
            name: asyncio.create_task(queue.get())
            for name, queue in self.queues.items()
        }
        stop = asyncio.create_task(self.stop_event.wait())
        try:
            while not self.stop_event.is_set():
                done, _ = await asyncio.wait(
                    {stop, *getters.values()}, return_when=asyncio.FIRST_COMPLETED
                )
                for name, task in list(getters.items()):
                    if task in done:
                        await self.handle(task.result())
                        getters[name] = asyncio.create_task(self.queues[name].get())
        finally:
            for task in (stop, *getters.values()):
                task.cancel()
            await asyncio.gather(stop, *getters.values(), return_exceptions=True)

    async def handle(self, event: Event) -> None:
        """Ein Eingangsereignis verarbeiten (auch direkt aus Tests)."""
        try:
            data = parse_sensor_event(event.name, event.payload)
            if isinstance(data, CameraInfo):
                self.add_camera(data, event.source)
                return
            if isinstance(data, Pose):
                out = self.person(data, event.source)
                name = "spatial.person"
            elif isinstance(data, PersonPresence):
                out = self.presence(data, event.source)
                name = "spatial.presence"
            else:
                return
        except (SchemaError, TransformError, ClockError) as error:
            self.dropped += 1
            log.warning("%s von %s verworfen: %s", event.name, event.source, error)
            return
        self.forwarded += 1
        await self.bus.publish(
            Event(
                source=self.source,
                name=name,
                payload=out,
                confidence=event.confidence,
            )
        )

    def _common(self, data: Pose | PersonPresence, node_id: str) -> dict[str, Any]:
        camera = camera_of(data.sensor, data.camera)
        key = camera_key(node_id, camera)
        offset = 0.0 if node_id == self.source else self.clock_offset(node_id)
        captured_at = data.captured_at
        if offset:
            captured_at = to_server_time(captured_at, offset)
        meta = self.cameras.get(key, {})
        return {
            "sensor": data.sensor,
            "camera": key,
            "camera_role": meta.get("role", "main"),
            "cameras": [key],
            "captured_at": captured_at,
            "clock_offset_s": offset,
            "fused": False,
        }

    def person(self, pose: Pose, node_id: str) -> dict[str, Any]:
        out = self._common(pose, node_id)
        out["person_index"] = pose.person_index
        out["camera_position"] = list(pose.position) if pose.position else None
        out["position"] = None
        out["position_status"] = "unknown"
        if pose.position is not None:
            # Lage zum Aufnahmezeitpunkt (Server-Zeit, wie die Lagen).
            transform = self.store.find(out["camera"], out["captured_at"])
            if transform is not None:
                out["position"] = [
                    round(value, 4) for value in transform.to_room(pose.position)
                ]
                out["position_status"] = pose.position_status
        return out

    def presence(self, presence: PersonPresence, node_id: str) -> dict[str, Any]:
        out = self._common(presence, node_id)
        out["count"] = presence.count
        return out

    def snapshot(self) -> dict[str, Any]:
        return {
            "strategy": STRATEGY,
            "cameras": dict(self.cameras),
            "forwarded": self.forwarded,
            "dropped": self.dropped,
        }
