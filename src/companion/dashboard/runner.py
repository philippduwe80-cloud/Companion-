"""Dashboard als Prozess (M1.6): ``python -m companion.dashboard``.

Betriebsarten:

- ``--stdin-feed``: vom Server gestartet (``feed.DashboardModule``). Die erste
  Zeile auf stdin ist ``hello`` (mit Token), danach folgen Momentaufnahmen
  und Ereignisse. Endet stdin, endet das Dashboard.
- ``--demo``: Vorführdaten ohne Server und Sensoren (Token aus
  ``COMPANION_DASHBOARD_TOKEN``).

Schaltwünsche aus dem Browser (M1.7, nur mit Token) gehen im Feed-Betrieb
als JSON-Zeile auf stdout an den Server zurück; in der Demo wirken sie
direkt auf den angezeigten Zustand.

Meldungen gehen auf stderr (``LEVEL name: text``, wie der Bild-Dienst).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import threading
from typing import BinaryIO

from .state import DashboardState

log = logging.getLogger("companion.dashboard")

EXIT_OK = 0
EXIT_FEED = 3
EXIT_SETUP = 4
HELLO_TIMEOUT_S = 30.0
REQUEST_EVENT = "privacy.request"


def stdout_requester(stream=None):
    """Schaltwunsch als Zeile ``{"name": "privacy.request", …}`` auf stdout."""
    lock = threading.Lock()

    def request(sensor: str, enabled: bool) -> None:
        line = json.dumps(
            {"name": REQUEST_EVENT, "data": {"sensor": sensor, "enabled": enabled}}
        )
        out = stream or sys.stdout
        with lock:
            out.write(line + "\n")
            out.flush()

    return request


def demo_requester(state: DashboardState):
    """Demo: Schalter wirkt sofort auf den angezeigten Zustand."""

    def request(sensor: str, enabled: bool) -> None:
        state.apply_privacy_demo(sensor, enabled)

    return request


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m companion.dashboard",
        description="Companion-Dashboard (FastAPI, nur lesend).",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--stdin-feed", action="store_true", help="Feed vom Server")
    mode.add_argument("--demo", action="store_true", help="Vorführdaten")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--transcripts", type=int, default=20)
    parser.add_argument("--verbose", action="store_true")
    return parser


def read_hello(stream: BinaryIO, timeout: float = HELLO_TIMEOUT_S) -> dict | None:
    """Liest die erste Zeile (``hello``) mit Zeitlimit; ``None`` bei Fehler."""
    result: list[bytes] = []
    reader = threading.Thread(
        target=lambda: result.append(stream.readline()), daemon=True
    )
    reader.start()
    reader.join(timeout)
    if not result or not result[0]:
        log.error("Keine hello-Zeile auf stdin erhalten.")
        return None
    try:
        hello = json.loads(result[0])
    except ValueError:
        hello = None
    if not isinstance(hello, dict) or hello.get("type") != "hello":
        log.error("Erste Zeile ist kein hello: %.200r", result[0])
        return None
    return hello


def start_stdin_reader(
    stream: BinaryIO, state: DashboardState, loop, on_eof
) -> threading.Thread:
    """Liest Zeilen in einem Thread und übergibt sie der Ereignisschleife."""

    def apply(line: bytes) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            state.invalid += 1
            return
        state.apply(message)

    def read() -> None:
        try:
            for line in stream:
                loop.call_soon_threadsafe(apply, line)
        except (OSError, ValueError) as error:
            log.warning("stdin: %s", error)
        loop.call_soon_threadsafe(state.set_connected, False)
        log.info("stdin geschlossen, Dashboard endet.")
        loop.call_soon_threadsafe(on_eof)

    thread = threading.Thread(target=read, name="dashboard-feed", daemon=True)
    thread.start()
    return thread


async def run_demo(
    state: DashboardState, stop: asyncio.Event, controls: bool = False
) -> None:
    from .demo import demo_lines

    for delay, line in demo_lines(controls=controls):
        state.apply(line)
        if delay:
            try:
                await asyncio.wait_for(stop.wait(), delay)
                return
            except TimeoutError:
                pass


async def serve(args, stream: BinaryIO | None) -> int:
    try:
        import uvicorn

        from .app import create_app
    except ImportError as error:
        log.error(
            "FastAPI/uvicorn fehlen (%s). Einrichtung: pip install -e '.[dashboard]'",
            error,
        )
        return EXIT_SETUP

    state = DashboardState(transcripts=args.transcripts)
    token = os.environ.get("COMPANION_DASHBOARD_TOKEN", "")
    if stream is not None:
        hello = await asyncio.to_thread(read_hello, stream)
        if hello is None:
            return EXIT_FEED
        token = str(hello.get("token") or "")
        state.apply(hello)
        on_request = stdout_requester() if hello.get("controls") else None
    else:
        on_request = demo_requester(state) if token else None

    app = create_app(state, token=token, on_request=on_request)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=args.host,
            port=args.port,
            log_config=None,
            access_log=False,
            lifespan="off",
        )
    )
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()

    def shutdown() -> None:
        stop.set()
        server.should_exit = True

    if stream is not None:
        start_stdin_reader(stream, state, loop, shutdown)
        producer = None
    else:
        producer = asyncio.create_task(
            run_demo(state, stop, controls=on_request is not None)
        )

    log.info(
        "Dashboard auf http://%s:%d/ (%s, Token %s)",
        args.host,
        args.port,
        "Feed vom Server" if stream is not None else "Demo",
        "an" if token else "aus",
    )
    try:
        await server.serve()
    finally:
        stop.set()
        if producer is not None:
            await asyncio.gather(producer, return_exceptions=True)
    if not server.started:
        log.error("Dashboard konnte nicht starten (Port %d belegt?)", args.port)
        return EXIT_SETUP
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        stream=sys.stderr,
        format="%(levelname)s %(name)s: %(message)s",
    )
    if not 0 < args.port <= 65535 or args.transcripts < 1:
        log.error("Ungültiger Port oder --transcripts < 1")
        return EXIT_SETUP
    stream = sys.stdin.buffer if args.stdin_feed else None
    try:
        return asyncio.run(serve(args, stream))
    except KeyboardInterrupt:
        return EXIT_OK
