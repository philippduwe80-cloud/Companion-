import asyncio
import time

from .bus import EventBus
from .events import Event
from .status import ModuleStatus


class CompanionCore:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.bus = EventBus()
        self.modules = []
        self.stop_event = asyncio.Event()

        self.max_restarts = 5
        self.restart_counts = {}
        self.restart_at = {}
        self.handled_tasks = {}
        self.failed_modules = set()

    def register(self, module):
        self.modules.append(module)
        self.restart_counts[module.name] = 0

        print(f"[CORE] Registriert: {module.name}")

    def status_snapshot(self):
        """Liefert den aktuellen Status aller Module."""
        result = {}

        for module in self.modules:
            result[module.name] = {
                "status": module.status.value,
                "restarts": self.restart_counts[module.name],
                "last_error": module.last_error,
            }

        return result

    def print_status(self):
        """Gibt eine lesbare Statusübersicht aus."""
        print("\n[CORE] MODULSTATUS")
        print("=================")

        for name, info in self.status_snapshot().items():
            print(
                f"{name}: {info['status']} | "
                f"Neustarts: {info['restarts']}"
            )

            if info["last_error"]:
                print(f"  Letzter Fehler: {info['last_error']}")

        print("=================\n")

    async def start(self):
        print(f"[CORE] Companion startet auf {self.node_id}")

        for module in self.modules:
            await module.start()

        await self.bus.publish(
            Event(
                source="core",
                name="system.startup",
                payload={"node_id": self.node_id}
            )
        )

        print("[CORE] Alle Module gestartet.")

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
                    repr(exception)
                    if exception
                    else "Modul wurde unerwartet beendet."
                )

            module.last_error = error
            print(f"[CORE] FEHLER in {name}: {error}")

            attempts = self.restart_counts[name]

            if attempts >= self.max_restarts:
                self.failed_modules.add(name)
                module.status = ModuleStatus.FAILED

                print(
                    f"[CORE] KRITISCH: {name} nach "
                    f"{attempts} Neustartversuchen deaktiviert."
                )
                continue

            attempts += 1
            self.restart_counts[name] = attempts

            delay = min(2 ** (attempts - 1), 16)
            module.status = ModuleStatus.RESTART_WAIT
            self.restart_at[name] = now + delay

            print(
                f"[CORE] Neustart {attempts}/{self.max_restarts} "
                f"für {name} in {delay} Sekunden."
            )

        for module in self.modules:
            name = module.name

            if name not in self.restart_at:
                continue

            if now < self.restart_at[name]:
                continue

            print(f"[CORE] Starte Modul erneut: {name}")

            del self.restart_at[name]
            await module.start()

    async def stop(self):
        print("[CORE] Shutdown eingeleitet.")
        self.stop_event.set()

        for module in reversed(self.modules):
            await module.stop()

        print("[CORE] Companion beendet.")

    async def run(self):
        await self.start()

        try:
            while not self.stop_event.is_set():
                await self.check_modules()
                await asyncio.sleep(1)

        finally:
            await self.stop()
