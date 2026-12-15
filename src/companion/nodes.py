"""Zusammensetzen und Starten der Knotenrollen (Server und Worker)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shlex
import signal
from dataclasses import replace

from companion.config import CameraConfig, CompanionConfig
from companion.core.clock import ClockMonitor
from companion.core.privacy import DEFAULT_FILE, PrivacyStore, SensorSwitch
from companion.core.registry import WorkerRegistry
from companion.core.runtime import CompanionCore
from companion.core.tasks import TaskManager
from companion.device.bridge import ProcessEventBridge
from companion.device.server import WorkerServer
from companion.device.switched import SwitchedBridge, WorkerPrivacy
from companion.device.worker import WorkerAgent
from companion.modules.heartbeat import HeartbeatModule
from companion.modules.observer import ObserverModule
from companion.modules.privacy import PrivacyModule
from companion.spatial.cameras import camera_info, camera_key
from companion.spatial.fusion import FusionModule

log = logging.getLogger(__name__)


def _install_signal_handlers(callback) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        # Nicht auf allen Plattformen verfügbar (z. B. Windows).
        with contextlib.suppress(NotImplementedError, RuntimeError):
            loop.add_signal_handler(sig, callback)


class ServerNode:
    """Zentraler Knoten: Core mit Modulen und Worker-Server."""

    def __init__(self, config: CompanionConfig, port: int | None = None):
        self.config = config
        self.core = CompanionCore(config.node.id)
        self.registry = WorkerRegistry()
        self.tasks = TaskManager(self.registry, source=config.node.id)
        self.clock = ClockMonitor(config.server.max_clock_offset)
        self.server = WorkerServer(
            registry=self.registry,
            task_manager=self.tasks,
            bus=self.core.bus,
            host=config.server.host,
            port=config.server.port if port is None else port,
            heartbeat_timeout=config.server.heartbeat_timeout,
            source=config.node.id,
            clock=self.clock,
        )
        # Observer zuerst registrieren, damit er keine Ereignisse verpasst.
        self.core.register(ObserverModule(self.core.bus, level=logging.INFO))
        self.core.register(HeartbeatModule(self.core.bus))
        # Datenschutz-Schalter (M1.7) vor den Sensoren, damit sie den Stand
        # beim Start schon kennen.
        self.switches = {
            "camera": SensorSwitch("camera"),
            "microphone": SensorSwitch("microphone"),
        }
        self.privacy = PrivacyModule(
            self.core.bus,
            PrivacyStore(config.resolve(DEFAULT_FILE)),
            self.switches,
            self.push_privacy,
            source=config.node.id,
        )
        self.core.register(self.privacy)
        # Zusammenführung (M1b.1) zwischen Erkennung und Weltmodell; kennt
        # eigene Kameras aus der Konfiguration, die der Worker per camera.info.
        self.fusion = FusionModule(
            self.core.bus, config.node.id, clock_offset=self.clock.offset
        )
        for camera in config.cameras:
            self.fusion.add_camera(camera_info(config.node.id, camera), config.node.id)
        self.core.register(self.fusion)
        if config.voice.enabled:
            self.core.register(
                build_voice_module(config, self.core.bus, self.switches["microphone"])
            )
        if config.dashboard.enabled:
            self.core.register(build_dashboard_module(self))

    def snapshot(self) -> dict:
        """Knoten- und Modulstatus für das Dashboard (M1.6)."""
        return {
            "node": self.config.node.id,
            "workers": self.registry.snapshot(),
            "modules": self.core.status_snapshot(),
            "bus_dropped": self.core.bus.dropped,
            "privacy": self.privacy.snapshot(),
            "clock": self.clock.snapshot(),
            "fusion": self.fusion.snapshot(),
        }

    async def push_privacy(self, states: dict[str, bool], node_id: str | None):
        """Schaltzustand als Aufgabe ``privacy.set`` an Worker schicken."""
        targets = (
            [node_id]
            if node_id is not None
            else [w.node_id for w in self.registry.online_workers()]
        )
        for target in targets:
            try:
                await self.tasks.assign(target, "privacy.set", {"sensors": states})
            except RuntimeError as error:
                log.warning("privacy.set an %s nicht zugestellt: %s", target, error)

    def stop(self) -> None:
        self.core.stop_event.set()

    async def run(self, console: bool = False) -> None:
        await self.server.start()
        console_task = None
        if console:
            console_task = asyncio.create_task(self._console())
            console_task.add_done_callback(lambda _: self.stop())

        try:
            await self.core.run()
        finally:
            if console_task:
                console_task.cancel()
                await asyncio.gather(console_task, return_exceptions=True)
            await self.server.stop()

    async def _console(self) -> None:
        print(
            "Befehle: workers | tasks | modules | task <fähigkeit> <aufgabentyp> | quit"
        )
        while True:
            try:
                line = await asyncio.to_thread(input, "companion> ")
            except EOFError:
                return
            parts = line.split()
            if not parts:
                continue
            command = parts[0]

            if command == "workers":
                print(
                    json.dumps(self.registry.snapshot(), indent=2, ensure_ascii=False)
                )
            elif command == "tasks":
                print(json.dumps(self.tasks.snapshot(), indent=2, ensure_ascii=False))
            elif command == "modules":
                print(json.dumps(self.core.status_snapshot(), indent=2))
            elif command == "task" and len(parts) == 3:
                try:
                    task = await self.tasks.submit_task(
                        parts[1],
                        parts[2],
                        {"message": "Grüße vom zentralen Companion-Core"},
                    )
                    print(f"Aufgabe {task.task_id} an {task.worker_id} vergeben.")
                except (RuntimeError, ValueError) as error:
                    print(f"Aufgabe nicht vergeben: {error}")
            elif command == "quit":
                return
            else:
                print("Unbekannter Befehl.")


def build_voice_module(config: CompanionConfig, bus, switch=None):
    """Audio-Dienst (M1.3) mit aufgelösten Pfaden (``~`` und relativ)."""
    from companion.voice.service import VoiceModule

    voice = config.voice
    voice = replace(
        voice,
        whisper_server=str(config.resolve(os.path.expanduser(voice.whisper_server))),
        model=str(config.resolve(os.path.expanduser(voice.model))),
    )
    log.info("Audio-Dienst aktiv: Quelle %s, Modell %s", voice.source, voice.model)
    return VoiceModule(bus, voice, config.node.id, switch=switch)


def build_dashboard_module(node: ServerNode):
    """Dashboard-Prozess (M1.6) in Debian-proot, gespeist vom Server."""
    from companion.dashboard.feed import DashboardModule, dashboard_command

    dash = node.config.dashboard
    command = dashboard_command(
        dash.launcher, dash.python, dash.host, dash.port, dash.transcripts
    )
    log.info(
        "Dashboard aktiv: http://%s:%d/ (Token %s)",
        dash.host,
        dash.port,
        "an" if dash.token else "aus",
    )
    return DashboardModule(
        node.core.bus,
        command,
        node.snapshot,
        node.config.node.id,
        token=dash.token,
        on_request=node.privacy.request,
        snapshot_interval=dash.snapshot_interval,
        min_delay=dash.restart_min_delay,
        max_delay=dash.restart_max_delay,
    )


async def run_server(config: CompanionConfig, console: bool = False) -> None:
    node = ServerNode(config)
    _install_signal_handlers(node.stop)
    await node.run(console=console)


def build_worker(config: CompanionConfig) -> WorkerAgent:
    worker = config.worker
    return WorkerAgent(
        node_id=config.node.id,
        device_model=config.node.device_model,
        host=worker.server_host,
        port=worker.server_port,
        capabilities=worker.capabilities,
        heartbeat_interval=worker.heartbeat_interval,
        connect_timeout=worker.connect_timeout,
        reconnect_min_delay=worker.reconnect_min_delay,
        reconnect_max_delay=worker.reconnect_max_delay,
    )


def vision_command(
    config: CompanionConfig, camera: CameraConfig | None = None
) -> list[str]:
    """Startbefehl des Bild-Dienstes (``python -m companion.perception``).

    Mit Launcher (Debian-proot) läuft der Befehl dort über ``sh -c``, damit
    ``~`` im Python-Pfad zum Home in Debian wird. Das Modell wird als
    absoluter Pfad übergeben; der Checkout ist in Debian unter demselben Pfad
    sichtbar (ein Checkout, D7).
    """
    vision = config.vision
    camera = camera or config.vision_cameras()[0]
    source = camera.source or vision.source
    args = [
        "-m",
        "companion.perception",
        "--watch-stdin",
        "--source",
        source,
        "--model",
        str(config.resolve(vision.model)),
        "--sensor",
        camera_key(config.node.id, camera.id),
        "--camera",
        camera.id,
        "--width",
        str(vision.width),
        "--num-poses",
        str(vision.num_poses),
        "--max-pose-rate",
        str(vision.max_pose_rate),
        "--presence-interval",
        str(vision.presence_interval),
    ]
    if source == "mock-rgbd" and camera.has_pose:
        pose = (*camera.position, *camera.orientation)
        args += ["--camera-pose", ",".join(f"{value:g}" for value in pose)]
    launcher = shlex.split(vision.launcher)
    if not launcher:
        return [os.path.expanduser(vision.python), *args]
    python = vision.python
    if python.startswith("~/"):
        python = "~/" + shlex.quote(python[2:])
    else:
        python = shlex.quote(python)
    return [*launcher, "sh", "-c", f"exec {python} {shlex.join(args)}"]


def build_vision_bridge(
    config: CompanionConfig, agent: WorkerAgent, camera: CameraConfig | None = None
):
    """Ein Bild-Dienst-Prozess je Kamera (Entscheidung D19)."""
    vision = config.vision
    camera = camera or config.vision_cameras()[0]
    command = vision_command(config, camera)
    log.info(
        "Bild-Dienst %s aktiv: Quelle %s, Modell %s",
        camera.id,
        camera.source or vision.source,
        vision.model,
    )
    name = "vision" if camera.id == "camera" else f"vision-{camera.id}"
    return ProcessEventBridge(
        name,
        command,
        agent.send_event,
        min_delay=vision.restart_min_delay,
        max_delay=vision.restart_max_delay,
    )


async def send_camera_info(config: CompanionConfig, agent: WorkerAgent) -> None:
    """``camera.info`` je Kamera an den Server (nach jeder Anmeldung)."""
    for camera in config.cameras:
        info = camera_info(config.node.id, camera)
        await agent.send_event(info.EVENT_NAME, info.to_data())


async def run_worker(config: CompanionConfig) -> None:
    agent = build_worker(config)
    camera = SensorSwitch("camera")
    privacy = WorkerPrivacy(
        PrivacyStore(config.resolve(DEFAULT_FILE)),
        {"camera": camera, "microphone": SensorSwitch("microphone")},
    )
    agent.register_handler("privacy.set", privacy.handle)
    visions: list[SwitchedBridge] = []
    if config.vision.enabled:
        for cam in config.vision_cameras():
            visions.append(
                SwitchedBridge(
                    build_vision_bridge(config, agent, cam),
                    camera,
                    camera_key(config.node.id, cam.id),
                    agent.send_event,
                )
            )

        async def report_cameras_off() -> None:
            for vision in visions:
                await vision.report_off()

        privacy.reporters["camera"] = report_cameras_off
    if config.cameras:
        agent.on_connect.append(lambda: send_camera_info(config, agent))

    def stop() -> None:
        agent.stop()
        for vision in visions:
            vision.stop()

    _install_signal_handlers(stop)
    if not visions:
        await agent.run()
        return
    jobs = [
        asyncio.create_task(agent.run()),
        *(asyncio.create_task(vision.run()) for vision in visions),
    ]
    try:
        await asyncio.gather(*jobs)
    finally:
        stop()
        await asyncio.gather(*jobs, return_exceptions=True)
