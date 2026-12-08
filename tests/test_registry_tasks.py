import pytest

from companion.core.registry import WorkerRegistry
from companion.core.tasks import TaskManager


class FakeConnection:
    def __init__(self, fail=False):
        self.sent = []
        self.closed = False
        self.fail = fail

    async def send(self, message):
        if self.fail:
            raise ConnectionError("weg")
        self.sent.append(message)

    async def close(self):
        self.closed = True


def payload(node_id="w1", caps=("worker_agent",)):
    return {
        "node_id": node_id,
        "device_model": "Mock",
        "architecture": "aarch64",
        "capabilities": [{"name": c, "loaded": True} for c in caps],
    }


@pytest.mark.parametrize(
    "bad",
    [
        {**payload(), "node_id": " "},
        {**payload(), "device_model": None},
        {**payload(), "architecture": 5},
        {**payload(), "capabilities": "x"},
        {**payload(), "capabilities": [{"nope": 1}]},
    ],
)
def test_register_validation(bad):
    with pytest.raises(ValueError):
        WorkerRegistry().register(bad, FakeConnection())


def test_reregistration_replaces_stale_connection():
    registry = WorkerRegistry()
    old, new = FakeConnection(), FakeConnection()

    record, replaced = registry.register(payload(), old)
    assert replaced is None and record.connect_count == 1

    record, replaced = registry.register(payload(), new)
    assert replaced is old
    assert record.connection is new and record.connect_count == 2

    # Die alte Verbindung darf die neue nicht abmelden.
    assert registry.disconnect("w1", old) is False
    assert registry.workers["w1"].status == "online"
    assert registry.disconnect("w1", new) is True
    assert registry.workers["w1"].status == "disconnected"


def test_heartbeat_and_snapshot():
    registry = WorkerRegistry()
    registry.register(payload(), FakeConnection())
    registry.heartbeat("w1", {"ram_available_mb": 100})
    assert registry.snapshot()["w1"]["resources"] == {"ram_available_mb": 100}
    with pytest.raises(ValueError):
        registry.heartbeat("unknown", {})
    with pytest.raises(ValueError):
        registry.heartbeat("w1", [])


def test_find_worker_by_capability():
    registry = WorkerRegistry()
    registry.register(payload("a", ("audio",)), FakeConnection())
    registry.register(payload("b", ("worker_agent",)), FakeConnection())
    assert registry.find_worker("audio").node_id == "a"
    assert registry.find_worker("camera") is None


def test_task_lifecycle(run):
    async def scenario():
        registry = WorkerRegistry()
        connection = FakeConnection()
        registry.register(payload(), connection)
        manager = TaskManager(registry)

        task = await manager.submit_task("worker_agent", "test", {"x": 1})
        assert connection.sent[0].type == "task_assign"
        assert connection.sent[0].payload["task_id"] == task.task_id

        manager.handle_status("w1", {"task_id": task.task_id, "status": "accepted"})
        manager.handle_status("w1", {"task_id": task.task_id, "status": "running"})
        with pytest.raises(ValueError):
            manager.handle_status("w1", {"task_id": task.task_id, "status": "accepted"})
        with pytest.raises(ValueError):
            manager.handle_result(
                "other", {"task_id": task.task_id, "status": "completed", "result": {}}
            )
        manager.handle_result(
            "w1", {"task_id": task.task_id, "status": "completed", "result": {"ok": 1}}
        )
        assert manager.tasks[task.task_id].status == "completed"
        with pytest.raises(ValueError, match="abgeschlossen"):
            manager.handle_result(
                "w1", {"task_id": task.task_id, "status": "completed", "result": {}}
            )

    run(scenario())


def test_submit_without_worker_or_with_dead_connection(run):
    async def scenario():
        registry = WorkerRegistry()
        manager = TaskManager(registry)
        with pytest.raises(RuntimeError, match="Kein verbundener Worker"):
            await manager.submit_task("worker_agent", "test")

        registry.register(payload(), FakeConnection(fail=True))
        with pytest.raises(RuntimeError, match="nicht zustellbar"):
            await manager.submit_task("worker_agent", "test")
        assert [t.status for t in manager.tasks.values()] == ["failed"]

    run(scenario())


def test_worker_disconnect_fails_open_tasks(run):
    async def scenario():
        registry = WorkerRegistry()
        registry.register(payload(), FakeConnection())
        manager = TaskManager(registry)
        task = await manager.submit_task("worker_agent", "test")
        lost = manager.worker_disconnected("w1")
        assert lost == [task]
        assert task.status == "failed"
        assert task.result == {"error": "worker_disconnected"}

    run(scenario())
