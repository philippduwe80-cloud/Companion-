import asyncio
from abc import ABC, abstractmethod

from .bus import EventBus
from .status import ModuleStatus


class CompanionModule(ABC):
    def __init__(self, name: str, bus: EventBus):
        self.name = name
        self.bus = bus
        self.stop_event = asyncio.Event()
        self.task = None

        self.status = ModuleStatus.STOPPED
        self.last_error = None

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

    async def start(self):
        if self.task and not self.task.done():
            return False

        self.stop_event.clear()
        self.status = ModuleStatus.STARTING

        self.task = asyncio.create_task(
            self._run_wrapper(),
            name=f"companion-{self.name}"
        )

        print(f"[CORE] Modul gestartet: {self.name}")
        return True

    async def stop(self):
        self.stop_event.set()

        if self.task and not self.task.done():
            self.status = ModuleStatus.STOPPING

            try:
                await asyncio.wait_for(
                    asyncio.shield(self.task),
                    timeout=5
                )
            except asyncio.TimeoutError:
                print(f"[CORE] Modul reagiert nicht: {self.name}")
                self.task.cancel()

        if self.task:
            await asyncio.gather(
                self.task,
                return_exceptions=True
            )

        self.status = ModuleStatus.STOPPED
        print(f"[CORE] Modul beendet: {self.name}")
