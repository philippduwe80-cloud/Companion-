import asyncio

from companion.core.module import CompanionModule, ModuleStatus
from companion.core.runtime import CompanionCore


class AlwaysFailModule(CompanionModule):
    def __init__(self, bus):
        super().__init__("failure-test", bus)
        self.run_count = 0

    async def run(self):
        self.run_count += 1

        print(f"[TEST] Startversuch Nummer {self.run_count}")

        raise RuntimeError(
            f"Simulierter Fehler Nr. {self.run_count}"
        )


async def main():
    core = CompanionCore("nord2-01-test")

    module = AlwaysFailModule(core.bus)
    core.register(module)

    await core.start()

    # Auf den vollständigen Neustartzyklus warten.
    while module.status != ModuleStatus.FAILED:
        await core.check_modules()
        await asyncio.sleep(0.2)

    core.print_status()

    print("[TEST] Tatsächliche Modulstarts:", module.run_count)
    print("[TEST] Neustartversuche:", core.restart_counts[module.name])
    print("[TEST] Endstatus:", module.status.value)

    # Erwartete Ergebnisse prüfen.
    assert module.run_count == 6, (
        "Erwartet: 1 Erststart + 5 Neustarts"
    )

    assert core.restart_counts[module.name] == 5
    assert module.status == ModuleStatus.FAILED

    print("[TEST] ERFOLGREICH: Modul wurde nach fünf Neustarts aufgegeben.")

    await core.stop()


if __name__ == "__main__":
    asyncio.run(main())
