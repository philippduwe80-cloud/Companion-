"""Server-Seite des Dashboards (M1.6): Teilprozess starten und speisen.

Der Server läuft in Termux, FastAPI nur in Debian-proot (D7, D10). Deshalb
startet ``DashboardModule`` das Dashboard als Teilprozess (wie der Worker den
Bild-Dienst, D12) und schreibt in dessen stdin JSON-Zeilen:

1. ``{"type": "hello", "token": …, "node": …}`` – einmal je Start
2. ``{"type": "snapshot", "workers": …, "modules": …}`` – alle
   ``snapshot_interval`` Sekunden
3. ``{"type": "event", "name": …, "source": …, …}`` – jedes Bus-Ereignis

Rückweg (M1.7, D15): Das Dashboard schreibt Schaltwünsche als
``{"name": "privacy.request", "data": {"sensor": …, "enabled": …}}`` auf
stdout. Sie werden nur angenommen, wenn ein Token gesetzt ist.

Das Token reist über stdin statt über die Kommandozeile, damit es nicht in
der Prozessliste steht. Bilder und Audio gibt es auf dem Bus nicht, also auch
nicht im Dashboard (D8). ``world_landmarks`` werden weggelassen, das
Dashboard zeichnet nur das 2D-Skelett.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shlex
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from companion.core.bus import WILDCARD
from companion.core.events import Event, utc_now
from companion.core.module import CompanionModule
from companion.device.bridge import ProcessEventBridge

FEED_VERSION = 1
QUEUE_SIZE = 500
# Felder, die das Dashboard nicht braucht (spart Rechenzeit im Teilprozess).
_DROP_FIELDS = {"vision.pose": ("world_landmarks",)}

Snapshot = Callable[[], dict[str, Any]]


def event_line(event: Event) -> dict[str, Any]:
    payload = event.payload
    drop = _DROP_FIELDS.get(event.name)
    if drop:
        payload = {k: v for k, v in payload.items() if k not in drop}
    return {
        "type": "event",
        "name": event.name,
        "source": event.source,
        "created_at": event.created_at,
        "confidence": event.confidence,
        "payload": payload,
    }


def encode_line(message: dict[str, Any]) -> bytes:
    return (json.dumps(message, ensure_ascii=False, default=str) + "\n").encode()


def dashboard_command(
    launcher: str,
    python: str,
    host: str,
    port: int,
    transcripts: int,
) -> list[str]:
    """Startbefehl ``python -m companion.dashboard --stdin-feed …``.

    Mit Launcher (Debian-proot) über ``sh -c``, damit ``~`` im Python-Pfad zum
    Home in Debian wird (wie ``nodes.vision_command``).
    """
    args = [
        "-m",
        "companion.dashboard",
        "--stdin-feed",
        "--host",
        host,
        "--port",
        str(port),
        "--transcripts",
        str(transcripts),
    ]
    parts = shlex.split(launcher)
    if not parts:
        return [os.path.expanduser(python), *args]
    if python.startswith("~/"):
        python = "~/" + shlex.quote(python[2:])
    else:
        python = shlex.quote(python)
    return [*parts, "sh", "-c", f"exec {python} {shlex.join(args)}"]


REQUEST_EVENT = "privacy.request"

# Schaltwunsch aus dem Dashboard: ``(sensor, enabled, by)`` (M1.7).
Request = Callable[[str, bool, str], Awaitable[None]]


class DashboardModule(CompanionModule):
    """Hält den Dashboard-Prozess am Laufen und speist ihn mit Daten."""

    # Beenden der Prozessgruppe dauert bis 2 × bridge.stop_timeout.
    stop_timeout = 12.0

    def __init__(
        self,
        bus,
        command: Sequence[str],
        snapshot: Snapshot,
        node_id: str,
        token: str = "",
        on_request: Request | None = None,
        snapshot_interval: float = 2.0,
        min_delay: float = 2.0,
        max_delay: float = 60.0,
    ):
        super().__init__("dashboard", bus)
        self.snapshot = snapshot
        self.node_id = node_id
        self.token = token
        self.on_request = on_request
        self.requests = 0
        self.snapshot_interval = snapshot_interval
        self.lines = 0
        self.bridge = ProcessEventBridge(
            "dashboard",
            command,
            self.handle_line,
            min_delay=min_delay,
            max_delay=max_delay,
            feed=self.feed,
        )

    async def run(self) -> None:
        self.bridge.stop_event.clear()
        bridge = asyncio.create_task(self.bridge.run())
        stopper = asyncio.create_task(self.stop_event.wait())
        try:
            await asyncio.wait({bridge, stopper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            self.bridge.stop()
            stopper.cancel()
            await asyncio.gather(stopper, return_exceptions=True)
            await bridge

    @property
    def controls(self) -> bool:
        """Schalten aus dem Browser nur mit Token (D15)."""
        return bool(self.token) and self.on_request is not None

    async def handle_line(self, name: str, data: dict[str, Any]) -> None:
        """Zeile auf stdout des Dashboards: nur ``privacy.request`` erlaubt."""
        if name != REQUEST_EVENT:
            self.log.warning("Unbekannte Zeile vom Dashboard verworfen: %s", name)
            return
        if not self.controls:
            self.log.warning("Schaltwunsch verworfen: Dashboard ohne Token")
            return
        sensor = data.get("sensor")
        enabled = data.get("enabled")
        try:
            await self.on_request(sensor, enabled, "dashboard")
        except ValueError as error:
            self.log.warning("Ungültiger Schaltwunsch vom Dashboard: %s", error)
            return
        self.requests += 1
        self.log.info("Dashboard schaltet %s %s", sensor, "an" if enabled else "aus")

    def hello(self) -> dict[str, Any]:
        return {
            "type": "hello",
            "feed_version": FEED_VERSION,
            "node": self.node_id,
            "token": self.token,
            "controls": self.controls,
            "sent_at": utc_now(),
        }

    def snapshot_line(self) -> dict[str, Any]:
        return {"type": "snapshot", "sent_at": utc_now(), **self.snapshot()}

    async def feed(self, stdin: asyncio.StreamWriter) -> None:
        """Schreibt hello, Momentaufnahmen und Ereignisse, bis der Prozess endet.

        Das Abo gilt nur, solange ein Prozess läuft; so laufen bei fehlendem
        Dashboard keine Queues voll.
        """
        queue = self.bus.subscribe(WILDCARD, maxsize=QUEUE_SIZE)
        loop = asyncio.get_running_loop()
        try:
            await self._write(stdin, self.hello())
            await self._write(stdin, self.snapshot_line())
            next_snapshot = loop.time() + self.snapshot_interval
            while True:
                timeout = max(0.0, next_snapshot - loop.time())
                event = None
                with contextlib.suppress(TimeoutError):
                    event = await asyncio.wait_for(queue.get(), timeout)
                if event is not None:
                    await self._write(stdin, event_line(event))
                if loop.time() >= next_snapshot:
                    await self._write(stdin, self.snapshot_line())
                    next_snapshot = loop.time() + self.snapshot_interval
        finally:
            self.bus.unsubscribe(WILDCARD, queue)

    async def _write(self, stdin: asyncio.StreamWriter, message: dict) -> None:
        stdin.write(encode_line(message))
        await stdin.drain()
        self.lines += 1
