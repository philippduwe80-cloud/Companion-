import asyncio

from companion.core.module import CompanionModule
from companion.core.runtime import CompanionCore
from companion.core.status import ModuleStatus
from companion.modules.heartbeat import HeartbeatModule
from companion.modules.observer import ObserverModule

from .conftest import wait_until


class AlwaysFailModule(CompanionModule):
    def __init__(self, bus):
        super().__init__("failure-test", bus)
        self.run_count = 0

    async def run(self):
        self.run_count += 1
        raise RuntimeError(f"Simulierter Fehler Nr. {self.run_count}")


class StubbornModule(CompanionModule):
    stop_timeout = 0.1

    def __init__(self, bus):
        super().__init__("stubborn", bus)

    async def run(self):
        while True:  # ignoriert stop_event absichtlich
            await asyncio.sleep(1)


def test_failing_module_is_restarted_then_disabled(run):
    async def scenario():
        core = CompanionCore("test", max_restart_delay=0.01)
        failed_events = core.bus.subscribe("module.failed")
        module = AlwaysFailModule(core.bus)
        core.register(module)
        await core.start()

        while module.status != ModuleStatus.FAILED:
            await core.check_modules()
            await asyncio.sleep(0.01)

        assert module.run_count == 6  # 1 Start + 5 Neustarts
        assert core.restart_counts[module.name] == 5
        assert "Simulierter Fehler" in module.last_error
        assert failed_events.get_nowait().payload["module"] == "failure-test"
        await core.stop()

    run(scenario())


def test_restart_delay_is_capped():
    core = CompanionCore("t", max_restart_delay=16)
    assert [core.restart_delay(n) for n in (1, 2, 3, 5, 6, 9)] == [1, 2, 4, 16, 16, 16]


def test_duplicate_module_name_rejected():
    core = CompanionCore("t")
    core.register(AlwaysFailModule(core.bus))
    try:
        core.register(AlwaysFailModule(core.bus))
    except ValueError:
        return
    raise AssertionError("ValueError erwartet")


def test_stubborn_module_is_cancelled_on_stop(run):
    async def scenario():
        core = CompanionCore("t")
        module = StubbornModule(core.bus)
        core.register(module)
        await core.start()
        await asyncio.sleep(0.05)
        await core.stop()
        assert module.status == ModuleStatus.STOPPED
        assert module.task.cancelled()

    run(scenario())


def test_run_loop_with_builtin_modules(run):
    async def scenario():
        core = CompanionCore("t", check_interval=0.01)
        observer = ObserverModule(core.bus)
        core.register(observer)
        core.register(HeartbeatModule(core.bus, interval=0.01))
        runner = asyncio.create_task(core.run())

        await wait_until(lambda: observer.seen >= 3)
        snapshot = core.status_snapshot()
        assert snapshot["heartbeat"]["status"] == "RUNNING"

        core.stop_event.set()
        await runner
        assert all(m.status == ModuleStatus.STOPPED for m in core.modules)

    run(scenario())
