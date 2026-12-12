"""Brücke: Ereignisse eines Teilprozesses an den Core weiterleiten (M1.4).

Der Worker in Termux startet einen Sensor-Prozess (z. B. den Bild-Dienst in
Debian-proot) und liest dessen stdout. Jede Zeile ist ein JSON-Objekt
``{"name": …, "data": {…}}`` und wird mit ``send(name, data)`` weitergereicht.
stderr des Prozesses landet im Log des Workers: eigene Meldungen
(``LEVEL companion…: …``) mit ihrer Stufe, Fremdausgaben (z. B. MediaPipe)
als DEBUG; endet der Prozess mit Fehler, werden die letzten Fremdzeilen als
WARNING nachgereicht (z. B. ein Traceback).

- Ohne Verbindung zum Core werden Ereignisse verworfen (gezählt), nicht
  gepuffert: Sensordaten sind nur kurz gültig.
- Endet der Prozess, wird er mit wachsender Wartezeit neu gestartet.
- Beim Beenden wird die ganze Prozessgruppe beendet (proot startet eigene
  Kindprozesse), erst mit SIGTERM, nach ``stop_timeout`` mit SIGKILL. stdin
  bleibt offen, damit der Prozess ein hartes Ende des Workers bemerkt
  (``--watch-stdin``).
- Optional schreibt ``feed`` in stdin (umgekehrte Richtung, z. B. Zustand an
  das Dashboard, M1.6). Bricht ``feed`` ab, wird der Prozess neu gestartet.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

log = logging.getLogger(__name__)

Send = Callable[[str, dict[str, Any]], Awaitable[None]]
# Schreibt fortlaufend in stdin des Prozesses (z. B. Dashboard, M1.6).
Feed = Callable[[asyncio.StreamWriter], Awaitable[None]]

MAX_LINE_BYTES = 1_000_000
TAIL_LINES = 20
_LEVELS = {
    name: getattr(logging, name) for name in ("DEBUG", "INFO", "WARNING", "ERROR")
}


class ProcessEventBridge:
    def __init__(
        self,
        name: str,
        command: Sequence[str],
        send: Send,
        min_delay: float = 2.0,
        max_delay: float = 60.0,
        stable_after: float = 60.0,
        stop_timeout: float = 5.0,
        env: dict[str, str] | None = None,
        feed: Feed | None = None,
    ):
        if not command:
            raise ValueError("Befehl darf nicht leer sein.")
        self.name = name
        self.command = list(command)
        self.send = send
        self.min_delay = min_delay
        self.max_delay = max_delay
        self.stable_after = stable_after
        self.stop_timeout = stop_timeout
        self.env = env
        self.feed = feed
        self.stop_event = asyncio.Event()
        self.process: asyncio.subprocess.Process | None = None
        self.starts = 0
        self.forwarded = 0
        self.dropped = 0
        self.invalid = 0
        self.last_exit: int | None = None
        self._tail: deque[str] = deque(maxlen=TAIL_LINES)

    # -- Ablauf --------------------------------------------------------------

    async def run(self) -> None:
        """Startet den Prozess dauerhaft neu, bis ``stop`` aufgerufen wird."""
        loop = asyncio.get_running_loop()
        attempt = 0
        while not self.stop_event.is_set():
            started = loop.time()
            try:
                await self._run_once()
            except OSError as error:
                log.error("%s: Start fehlgeschlagen: %s", self.name, error)
            if self.stop_event.is_set():
                break
            # Lief der Prozess lange genug, beginnt der Backoff von vorn.
            attempt = 1 if loop.time() - started >= self.stable_after else attempt + 1
            delay = min(self.min_delay * 2 ** (attempt - 1), self.max_delay)
            log.warning(
                "%s: Prozess beendet (Code %s), Neustart in %.0f s",
                self.name,
                self.last_exit,
                delay,
            )
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.stop_event.wait(), delay)
        log.info(
            "%s: beendet, %d weitergeleitet, %d ohne Verbindung verworfen, %d ungültig",
            self.name,
            self.forwarded,
            self.dropped,
            self.invalid,
        )

    def stop(self) -> None:
        self.stop_event.set()

    async def _run_once(self) -> None:
        self.starts += 1
        log.info("%s: starte %s", self.name, " ".join(self.command))
        process = await asyncio.create_subprocess_exec(
            *self.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=MAX_LINE_BYTES,
            start_new_session=True,
            env=self.env,
        )
        self.process = process
        readers = [
            asyncio.create_task(self._read_stdout(process.stdout)),
            asyncio.create_task(self._read_stderr(process.stderr)),
        ]
        feeder = None
        if self.feed is not None:
            feeder = asyncio.create_task(self._run_feed(process.stdin))
        waiter = asyncio.create_task(process.wait())
        stopper = asyncio.create_task(self.stop_event.wait())
        try:
            await asyncio.wait({waiter, stopper}, return_when=asyncio.FIRST_COMPLETED)
            if not waiter.done():
                await self._terminate(process)
            # Restliche Ausgabe noch lesen, dann aufräumen.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(asyncio.gather(*readers), 2.0)
        finally:
            if feeder is not None:
                feeder.cancel()
            stopper.cancel()
            for task in readers:
                task.cancel()
            await asyncio.gather(*readers, stopper, return_exceptions=True)
            if feeder is not None:
                await asyncio.gather(feeder, return_exceptions=True)
            if process.returncode is None:
                await self._terminate(process)
            await asyncio.gather(waiter, return_exceptions=True)
            if process.stdin is not None:
                process.stdin.close()
            self.last_exit = process.returncode
            self.process = None
            if self.last_exit and not self.stop_event.is_set() and self._tail:
                log.warning(
                    "%s: letzte Ausgaben:\n%s", self.name, "\n".join(self._tail)
                )
            self._tail.clear()

    async def _terminate(self, process: asyncio.subprocess.Process) -> None:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if process.returncode is not None:
                return
            self._signal_group(process, sig)
            try:
                await asyncio.wait_for(process.wait(), self.stop_timeout)
                return
            except TimeoutError:
                log.warning("%s: reagiert nicht auf %s", self.name, sig.name)

    def _signal_group(self, process, sig) -> None:
        try:
            os.killpg(process.pid, sig)
        except (ProcessLookupError, PermissionError):
            with contextlib.suppress(ProcessLookupError):
                process.send_signal(sig)

    async def _run_feed(self, stdin: asyncio.StreamWriter) -> None:
        """Speist stdin; endet der Prozess, endet auch das Schreiben."""
        try:
            await self.feed(stdin)
        except (BrokenPipeError, ConnectionResetError):
            log.debug("%s: stdin geschlossen", self.name)
        except Exception:
            log.exception("%s: Fehler beim Schreiben nach stdin", self.name)
            if self.process is not None:
                await self._terminate(self.process)

    # -- Ausgaben ------------------------------------------------------------

    async def _read_stdout(self, stream: asyncio.StreamReader) -> None:
        while True:
            try:
                line = await stream.readline()
            except ValueError:
                # Zeile zu lang: Rest verwerfen.
                self.invalid += 1
                log.warning("%s: Zeile zu lang, verworfen", self.name)
                continue
            if not line:
                return
            await self._forward(line)

    async def _forward(self, line: bytes) -> None:
        try:
            message = json.loads(line)
            name = message["name"]
            data = message["data"]
            if not isinstance(name, str) or not isinstance(data, dict):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            self.invalid += 1
            log.warning("%s: ungültige Zeile verworfen: %.200r", self.name, line)
            return
        try:
            await self.send(name, data)
            self.forwarded += 1
        except ConnectionError:
            self.dropped += 1
            if self.dropped == 1 or self.dropped % 100 == 0:
                log.info(
                    "%s: keine Verbindung zum Core, %d Ereignisse verworfen",
                    self.name,
                    self.dropped,
                )

    async def _read_stderr(self, stream: asyncio.StreamReader) -> None:
        while True:
            try:
                line = await stream.readline()
            except ValueError:
                continue
            if not line:
                return
            text = line.decode("utf-8", "replace").rstrip()
            if text:
                self._log_stderr(text)

    def _log_stderr(self, text: str) -> None:
        level_name, _, rest = text.partition(" ")
        level = _LEVELS.get(level_name)
        if level is not None and rest.startswith("companion"):
            log.log(level, "%s| %s", self.name, rest)
        else:
            self._tail.append(text)
            log.debug("%s| %s", self.name, text)
