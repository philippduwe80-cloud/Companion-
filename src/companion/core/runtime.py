"""Companion-Core: startet Module und überwacht sie (Supervisor)."""

import asyncio
import logging
import time

from .bus import EventBus
from .events import Event
from .module import CompanionModule
from .status import ModuleStatus

log = logging.getLogger(__name__)


class CompanionCore:
    """Startet registrierte Module und startet abgestürzte Module neu.

    Neustarts erfolgen mit exponentiellem Backoff (1, 2, 4, … höchstens
    ``max_restart_delay`` Sekunden). Nach ``max_restarts`` Fehlversuchen wird
    ein Modul als ``FAILED`` markiert und nicht mehr gestartet.
    """

    def __init__(
        self,
        node_id: str,
        bus: EventBus | None = None,
        max_restarts: int = 5,
        max_restart_delay: float = 16.0,
        check_interval: float = 1.0,
    ):
        self.node_id = node_id
        self.bus = bus or EventBus()
        self.modules: list[CompanionModule] = []
        self.stop_event = asyncio.Event()

        self.max_restarts = max_restarts
        self.max_restart_delay = max_restart_delay
        self.check_interval = check_interval
        self.restart_counts: dict[str, int] = {}
        self.restart_at: dict[str, float] = {}
        self.handled_tasks: dict[str, asyncio.Task] = {}
        self.failed_modules: set[str] = set()

    def register(self, module: CompanionModule) -> None:
        if module.name in self.restart_counts:
            raise ValueError(f"Modulname bereits registriert: {module.name}")

        self.modules.append(module)
        self.restart_counts[module.name] = 0
        log.info("Modul registriert: %s", module.name)

    def status_snapshot(self) -> dict:
        """Liefert den aktuellen Status aller Module."""
        return {
            module.name: {
                "status": module.status.value,
                "restarts": self.restart_counts[module.name],
                "last_error": module.last_error,
            }
            for module in self.modules
        }

    def restart_delay(self, attempt: int) -> float:
        return min(2 ** (attempt - 1), self.max_restart_delay)

    async def start(self):
        log.info("Companion-Core startet auf %s", self.node_id)

        for module in self.modules:
            await module.start()

        await self.bus.publish(
            Event(
                source="core",
                name="system.startup",
                payload={"node_id": self.node_id},
            )
        )

        log.info("Alle Module gestartet.")

    async def check_modules(self):
        now = time.monotonic()

        for module in self.modules:
            name = module.name
            task = module.task

            if name in self.failed_modules:
                continue

            if task is None or not task.done():
                continue

            if self.handled_tasks.get(name) is task:
                continue

            self.handled_tasks[name] = task

            if task.cancelled():
                error = "Task wurde unerwartet abgebrochen."
            else:
                exception = task.exception()
                error = (
                    repr(exception) if exception else "Modul wurde unerwartet beendet."
                )

            module.last_error = error
            log.error("Fehler in Modul %s: %s", name, error)

            attempts = self.restart_counts[name]

            if attempts >= self.max_restarts:
                self.failed_modules.add(name)
                module.status = ModuleStatus.FAILED
                log.critical(
                    "Modul %s nach %d Neustartversuchen deaktiviert.",
                    name,
                    attempts,
                )
                await self.bus.publish(
                    Event(
                        source="core",
                        name="module.failed",
                        payload={"module": name, "error": error},
                    )
                )
                continue

            attempts += 1
            self.restart_counts[name] = attempts

            delay = self.restart_delay(attempts)
            module.status = ModuleStatus.RESTART_WAIT
            self.restart_at[name] = now + delay

            log.warning(
                "Neustart %d/%d für %s in %s Sekunden.",
                attempts,
                self.max_restarts,
                name,
                delay,
            )

        for module in self.modules:
            name = module.name

            if name not in self.restart_at or now < self.restart_at[name]:
                continue

            log.info("Starte Modul erneut: %s", name)
            del self.restart_at[name]
            await module.start()

    async def stop(self):
        log.info("Shutdown eingeleitet.")
        self.stop_event.set()

        for module in reversed(self.modules):
            await module.stop()

        log.info("Companion-Core beendet.")

    async def run(self):
        """Startet alle Module und überwacht sie bis ``stop_event`` gesetzt ist."""
        await self.start()

        try:
            while not self.stop_event.is_set():
                await self.check_modules()
                try:
                    await asyncio.wait_for(
                        self.stop_event.wait(), timeout=self.check_interval
                    )
                except TimeoutError:
                    pass
        finally:
            await self.stop()
