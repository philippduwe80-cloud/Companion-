from datetime import datetime, timezone
from uuid import uuid4


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class TaskManager:
    def __init__(self, registry):
        self.registry = registry
        self.tasks = {}
        self.demo_sent = False

    async def assign_demo_task(self, worker_id):
        if self.demo_sent:
            return

        task_id = str(uuid4())

        task = {
            "task_id": task_id,
            "task_type": "test",
            "required_capability": "worker_agent",
            "worker_id": worker_id,
            "status": "assigned",
            "created_at": utc_now(),
            "result": None,
        }

        self.tasks[task_id] = task

        await self.registry.send_to(
            worker_id,
            {
                "type": "task_assign",
                "payload": {
                    "task_id": task_id,
                    "task_type": "test",
                    "parameters": {
                        "message": "Grüße vom zentralen Companion-Core"
                    },
                },
            },
        )

        self.demo_sent = True

        print(
            f"[TASK] Aufgabe {task_id} an {worker_id} vergeben."
        )

    def handle_result(self, worker_id, payload):
        task_id = payload.get("task_id")
        task = self.tasks.get(task_id)

        if task is None:
            raise ValueError(f"Unbekannte Aufgabe: {task_id}")

        if task["worker_id"] != worker_id:
            raise ValueError("Ergebnis stammt vom falschen Worker.")

        if task["status"] != "assigned":
            raise ValueError("Aufgabe wurde bereits abgeschlossen.")

        status = payload.get("status")

        if status not in ("completed", "failed"):
            raise ValueError("Ungültiger Aufgabenstatus.")

        result = payload.get("result")

        if not isinstance(result, dict):
            raise ValueError("result muss ein JSON-Objekt sein.")

        task["status"] = status
        task["result"] = result
        task["finished_at"] = utc_now()

        print(f"\n[TASK] Ergebnis von {worker_id}")
        print(f"[TASK] Aufgabe: {task_id}")
        print(f"[TASK] Status: {status}")
        print(f"[TASK] Ergebnisdaten: {result}\n")

    def print_status(self):
        print("\n[TASK] AUFGABENÜBERSICHT")

        if not self.tasks:
            print("Keine Aufgaben vorhanden.")

        for task_id, task in self.tasks.items():
            print(
                f"{task_id}: {task['status']} "
                f"| Worker: {task['worker_id']}"
            )

        print()
