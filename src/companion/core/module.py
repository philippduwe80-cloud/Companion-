"""Basisklasse für Companion-Module, die der Core startet und überwacht."""

import asyncio
import logging
from abc import ABC, abstractmethod

from .bus import EventBus
from .status import ModuleStatus

log = logging.getLogger(__name__)


class CompanionModule(ABC):
    """Ein eigenständiger, einzeln start- und testbarer Dienst.

    Unterklassen implementieren ``run`` und prüfen regelmäßig
    ``self.stop_event``. Wirft ``run`` eine Ausnahme oder endet unerwartet,
    startet der Core das Modul mit Backoff neu (siehe ``CompanionCore``).
    """

    stop_timeout = 5.0

    def __init__(self, name: str, bus: EventBus):
        self.name = name
        self.bus = bus
        self.stop_event = asyncio.Event()
        self.task: asyncio.Task | None = None

        self.status = ModuleStatus.STOPPED
        self.last_error: str | None = None
        self.log = logging.getLogger(f"companion.module.{name}")

    @abstractmethod
    async def run(self):
        """Hauptfunktion des Moduls."""
        raise NotImplementedError

    async def _run_wrapper(self):
        self.status = ModuleStatus.RUNNING

        try:
            await self.run()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self.last_error = repr(error)
            raise

    async def start(self) -> bool:
        if self.task and not self.task.done():
            return False

        self.stop_event.clear()
        self.status = ModuleStatus.STARTING

        self.task = asyncio.create_task(
            self._run_wrapper(),
            name=f"companion-{self.name}",
        )

        log.info("Modul gestartet: %s", self.name)
        return True

    async def stop(self):
        self.stop_event.set()

        if self.task and not self.task.done():
            self.status = ModuleStatus.STOPPING

            try:
                await asyncio.wait_for(
                    asyncio.shield(self.task),
                    timeout=self.stop_timeout,
                )
            except TimeoutError:
                log.warning("Modul reagiert nicht, wird abgebrochen: %s", self.name)
                self.task.cancel()
            except Exception:
                # Fehler des Moduls wurden bereits in last_error festgehalten.
                pass

        if self.task:
            await asyncio.gather(self.task, return_exceptions=True)

        self.status = ModuleStatus.STOPPED
        log.info("Modul beendet: %s", self.name)
