import argparse
import asyncio

from companion.core.registry import WorkerRegistry
from companion.core.tasks import TaskManager
from companion.device.network import WorkerServer


async def command_loop(registry, task_manager):
    print("\n[CORE] Befehle:")
    print("  workers")
    print("  tasks")
    print("  task <fähigkeit> <aufgabentyp>")
    print("  quit\n")

    while True:
        try:
            command = await asyncio.to_thread(input, "companion> ")
        except EOFError:
            return

        parts = command.strip().split()

        if not parts:
            continue

        if parts[0] == "workers":
            registry.print_status()

        elif parts[0] == "tasks":
            task_manager.print_status()

        elif parts[0] == "task":
            if len(parts) != 3:
                print("Verwendung: task <fähigkeit> <aufgabentyp>")
                continue

            capability = parts[1]
            task_type = parts[2]

            try:
                await task_manager.submit_task(
                    required_capability=capability,
                    task_type=task_type,
                    parameters={
                        "message": "Grüße vom zentralen Companion-Core"
                    },
                )
            except (RuntimeError, ValueError) as error:
                print(f"[CORE] Aufgabe nicht vergeben: {error}")

        elif parts[0] == "quit":
            return

        else:
            print("Unbekannter Befehl.")


async def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)

    args = parser.parse_args()

    registry = WorkerRegistry()
    task_manager = TaskManager(registry)

    server = WorkerServer(
        registry=registry,
        task_manager=task_manager,
        host=args.host,
        port=args.port,
    )

    await server.start()
    print("[CORE] Zentraler Companion-Core gestartet.")

    command_task = asyncio.create_task(
        command_loop(registry, task_manager)
    )

    try:
        await command_task
    finally:
        command_task.cancel()
        await asyncio.gather(command_task, return_exceptions=True)
        await server.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[CORE] Beendet.")
