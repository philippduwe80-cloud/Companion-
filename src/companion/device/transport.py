"""Gemeinsame TCP-Transportschicht für Server und Worker (JSON-Zeilen)."""

from __future__ import annotations

import asyncio
import logging
import socket

from .protocol import MAX_LINE_BYTES, Message, ProtocolError, decode, encode

log = logging.getLogger(__name__)

SEND_TIMEOUT = 10.0


def enable_keepalive(
    writer: asyncio.StreamWriter,
    idle: int = 10,
    interval: int = 5,
    count: int = 3,
) -> None:
    """Aktiviert TCP-Keepalive, damit tote Verbindungen auch auf
    Betriebssystemebene erkannt werden. Fehlende Optionen werden ignoriert."""
    sock = writer.get_extra_info("socket")
    if sock is None:
        return

    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for name, value in (
            ("TCP_KEEPIDLE", idle),
            ("TCP_KEEPINTVL", interval),
            ("TCP_KEEPCNT", count),
        ):
            option = getattr(socket, name, None)
            if option is not None:
                sock.setsockopt(socket.IPPROTO_TCP, option, value)
    except OSError as error:
        log.debug("TCP-Keepalive nicht verfügbar: %s", error)


class LineConnection:
    """Eine TCP-Verbindung, die ``Message``-Objekte als JSON-Zeilen austauscht.

    ``send`` ist nebenläufig sicher. ``receive`` gibt ``None`` zurück, wenn die
    Gegenseite die Verbindung geschlossen hat.
    """

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        allowed_incoming: frozenset[str],
        send_timeout: float = SEND_TIMEOUT,
    ):
        self.reader = reader
        self.writer = writer
        self.allowed_incoming = allowed_incoming
        self.send_timeout = send_timeout
        self.node_id: str | None = None
        self.closed = False
        self._write_lock = asyncio.Lock()
        self.peer = writer.get_extra_info("peername")

    async def send(self, message: Message) -> None:
        if self.closed:
            raise ConnectionError("Verbindung ist geschlossen.")

        raw = encode(message)
        try:
            async with self._write_lock:
                self.writer.write(raw)
                await asyncio.wait_for(self.writer.drain(), self.send_timeout)
        except TimeoutError as error:
            raise ConnectionError("Senden blockiert (Timeout).") from error
        except (OSError, RuntimeError) as error:
            raise ConnectionError(f"Senden fehlgeschlagen: {error}") from error

    async def receive(self, timeout: float | None = None) -> Message | None:
        """Liest die nächste Nachricht.

        Wirft ``TimeoutError`` nach ``timeout`` Sekunden ohne Daten und
        ``ProtocolError`` bei ungültigen Nachrichten (Verbindung bleibt nutzbar,
        außer bei zu langen Zeilen).
        """
        try:
            raw = await asyncio.wait_for(self.reader.readline(), timeout)
        except (asyncio.LimitOverrunError, ValueError) as error:
            # Zeile länger als MAX_LINE_BYTES: Datenstrom ist nicht mehr
            # synchron, Verbindung muss geschlossen werden.
            raise ConnectionError(
                f"Zeile überschreitet {MAX_LINE_BYTES} Bytes"
            ) from error
        except OSError as error:
            raise ConnectionError(str(error)) from error

        if not raw:
            return None

        if not raw.endswith(b"\n"):
            # EOF mitten in einer Zeile.
            return None

        return decode(raw, self.allowed_incoming)

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True

        self.writer.close()
        try:
            await asyncio.wait_for(self.writer.wait_closed(), 2)
        except (TimeoutError, OSError, ConnectionError):
            pass


__all__ = ["LineConnection", "ProtocolError", "enable_keepalive"]
