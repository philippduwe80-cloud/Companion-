import asyncio
import tomllib
from pathlib import Path

from companion.core.runtime import CompanionCore
from companion.modules.heartbeat import HeartbeatModule
from companion.modules.observer import ObserverModule


BASE_DIR = Path(__file__).resolve().parents[1]


async def main():
    with open(BASE_DIR / "config" / "node.toml", "rb") as f:
        config = tomllib.load(f)

    core = CompanionCore(config["node_id"])

    # Observer zuerst starten, damit er keine Ereignisse verpasst.
    core.register(ObserverModule(core.bus))
    core.register(HeartbeatModule(core.bus))

    await core.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[CORE] Programm durch Benutzer unterbrochen.")
