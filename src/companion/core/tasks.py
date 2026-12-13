"""Vergabe von Aufgaben an Worker und Verfolgung ihres Zustands.

Zustände: assigned -> accepted -> running -> completed | failed.
Bricht die Verbindung eines Workers ab, werden seine offenen Aufgaben als
``failed`` (Grund ``worker_disconnected``) markiert. Es gibt in M0 keine
automatische Neuvergabe.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from companion.device.protocol import Message, MessageType

from .events import utc_now
from .registry import WorkerRegistry

log = logging.getLogger(__name__)

OPEN_STATES = ("assigned", "accepted", "running")
FINAL_STATES = ("completed", "failed")

# Erlaubte Übergänge für task_status-Meldungen.
_STATUS_TRANSITIONS = {
    "assigned": {"accepted", "running"},
    "accepted": {"running"},
    "running": set(),
}


@dataclass
class Task:
    task_id: str
    task_type: str
    required_capability: str
    worker_id: str
    parameters: dict[str, Any]
    status: str = "assigned"
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    finished_at: str | None = None
    result: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_type": self.task_type,
            "required_capability": self.required_capability,
            "worker_id": self.worker_id,
            "parameters": self.parameters,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "finished_at": self.finished_at,
            "result": self.result,
        }


class TaskManager:
    def __init__(self, registry: WorkerRegistry, source: str = "core"):
        self.registry = registry
        self.source = source
        self.tasks: dict[str, Task] = {}

    async def submit_task(
        self,
        required_capability: str,
        task_type: str,
        parameters: dict[str, Any] | None = None,
    ) -> Task:
        """Vergibt eine Aufgabe an einen passenden, verbundenen Worker.

        Wirft ``RuntimeError``, wenn kein Worker die Fähigkeit hat.
        """
        if not required_capability or not task_type:
            raise ValueError("Fähigkeit und Aufgabentyp sind Pflicht.")

        parameters = parameters or {}
        if not isinstance(parameters, dict):
            raise ValueError("parameters muss ein dict sein.")

        worker = self.registry.find_worker(required_capability)
        if worker is None:
            raise RuntimeError(
                f"Kein verbundener Worker mit Fähigkeit '{required_capability}'."
            )
        return await self.assign(
            worker.node_id, task_type, parameters, required_capability
        )

    async def assign(
        self,
        worker_id: str,
        task_type: str,
        parameters: dict[str, Any],
        required_capability: str = "",
    ) -> Task:
        """Vergibt eine Aufgabe an genau diesen Worker (z. B. ``privacy.set``).

        Wirft ``RuntimeError``, wenn er nicht verbunden ist.
        """
        task = Task(
            task_id=str(uuid4()),
            task_type=task_type,
            required_capability=required_capability,
            worker_id=worker_id,
            parameters=parameters,
        )
        self.tasks[task.task_id] = task

        try:
            await self.registry.send_to(
                worker_id,
                Message(
                    type=MessageType.TASK_ASSIGN,
                    source=self.source,
                    payload={
                        "task_id": task.task_id,
                        "task_type": task_type,
                        "parameters": parameters,
                    },
                ),
            )
        except ConnectionError as error:
            self._finish(task, "failed", {"error": str(error)})
            raise RuntimeError(f"Aufgabe nicht zustellbar: {error}") from error

        log.info(
            "Aufgabe %s (%s) an %s vergeben.",
            task.task_id,
            task_type,
            worker_id,
        )
        return task

    def _get_own_task(self, worker_id: str, payload: dict) -> Task:
        task_id = payload.get("task_id")
        task = self.tasks.get(task_id) if isinstance(task_id, str) else None

        if task is None:
            raise ValueError(f"Unbekannte Aufgabe: {task_id}")

        if task.worker_id != worker_id:
            raise ValueError("Meldung stammt vom falschen Worker.")

        if task.status in FINAL_STATES:
            raise ValueError("Aufgabe wurde bereits abgeschlossen.")

        return task

    def handle_status(self, worker_id: str, payload: dict) -> Task:
        """Verarbeitet eine Zwischenmeldung (accepted/running)."""
        task = self._get_own_task(worker_id, payload)
        status = payload.get("status")

        if status not in _STATUS_TRANSITIONS.get(task.status, set()):
            raise ValueError(f"Ungültiger Statuswechsel {task.status} -> {status}")

        task.status = status
        task.updated_at = utc_now()
        log.info("Aufgabe %s: %s", task.task_id, status)
        return task

    def handle_result(self, worker_id: str, payload: dict) -> Task:
        """Verarbeitet das Endergebnis (completed/failed)."""
        task = self._get_own_task(worker_id, payload)
        status = payload.get("status")

        if status not in FINAL_STATES:
            raise ValueError("Ungültiger Aufgabenstatus.")

        result = payload.get("result")
        if not isinstance(result, dict):
            raise ValueError("result muss ein JSON-Objekt sein.")

        self._finish(task, status, result)
        log.info("Ergebnis für Aufgabe %s von %s: %s", task.task_id, worker_id, status)
        return task

    def worker_disconnected(self, worker_id: str) -> list[Task]:
        """Markiert offene Aufgaben eines getrennten Workers als fehlgeschlagen."""
        lost = [
            task
            for task in self.tasks.values()
            if task.worker_id == worker_id and task.status in OPEN_STATES
        ]
        for task in lost:
            self._finish(task, "failed", {"error": "worker_disconnected"})
            log.warning(
                "Aufgabe %s verloren: Worker %s getrennt.", task.task_id, worker_id
            )
        return lost

    def _finish(self, task: Task, status: str, result: dict[str, Any]) -> None:
        task.status = status
        task.result = result
        task.updated_at = task.finished_at = utc_now()

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {task_id: task.to_dict() for task_id, task in self.tasks.items()}
