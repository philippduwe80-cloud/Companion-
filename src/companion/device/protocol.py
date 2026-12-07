"""Netzwerkprotokoll zwischen Core (Server) und Worker-Knoten.

Zeilenbasiertes JSON über TCP: jede Nachricht ist ein JSON-Objekt in einer
Zeile (UTF-8, abgeschlossen mit ``\\n``). Vollständige Beschreibung:
docs/API.md.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from companion.core.events import utc_now

SCHEMA_VERSION = 1
MAX_LINE_BYTES = 1024 * 1024


class MessageType:
    """Erlaubte Nachrichtentypen."""

    # Worker -> Core
    REGISTER = "register"
    HEARTBEAT = "heartbeat"
    TASK_STATUS = "task_status"
    TASK_RESULT = "task_result"
    EVENT = "event"
    # Core -> Worker
    REGISTERED = "registered"
    HEARTBEAT_ACK = "heartbeat_ack"
    TASK_ASSIGN = "task_assign"
    ERROR = "error"


WORKER_TO_CORE = frozenset(
    {
        MessageType.REGISTER,
        MessageType.HEARTBEAT,
        MessageType.TASK_STATUS,
        MessageType.TASK_RESULT,
        MessageType.EVENT,
    }
)
CORE_TO_WORKER = frozenset(
    {
        MessageType.REGISTERED,
        MessageType.HEARTBEAT_ACK,
        MessageType.TASK_ASSIGN,
        MessageType.ERROR,
    }
)


class ProtocolError(ValueError):
    """Nachricht verletzt das Protokoll."""


@dataclass(frozen=True)
class Message:
    type: str
    source: str
    payload: dict[str, Any] = field(default_factory=dict)
    message_id: str = field(default_factory=lambda: str(uuid4()))
    timestamp: str = field(default_factory=utc_now)
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "schema_version": self.schema_version,
            "message_id": self.message_id,
            "timestamp": self.timestamp,
            "source": self.source,
            "payload": self.payload,
        }


def encode(message: Message) -> bytes:
    """Serialisiert eine Nachricht als eine JSON-Zeile."""
    raw = (
        json.dumps(message.to_dict(), separators=(",", ":"), ensure_ascii=False) + "\n"
    ).encode("utf-8")

    if len(raw) > MAX_LINE_BYTES:
        raise ProtocolError(
            f"Nachricht zu groß ({len(raw)} Bytes, max. {MAX_LINE_BYTES})"
        )
    return raw


def decode(raw: bytes, allowed_types: frozenset[str] | None = None) -> Message:
    """Liest und prüft eine JSON-Zeile. Wirft ``ProtocolError`` bei Fehlern."""
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ProtocolError(f"Kein gültiges JSON: {error}") from error

    if not isinstance(data, dict):
        raise ProtocolError("Nachricht muss ein JSON-Objekt sein.")

    version = data.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ProtocolError(
            f"Nicht unterstützte schema_version {version!r} (erwartet {SCHEMA_VERSION})"
        )

    message_type = data.get("type")
    if not isinstance(message_type, str):
        raise ProtocolError("Feld 'type' fehlt.")
    if allowed_types is not None and message_type not in allowed_types:
        raise ProtocolError(f"Unbekannter Nachrichtentyp: {message_type}")

    source = data.get("source")
    if not isinstance(source, str) or not source:
        raise ProtocolError("Feld 'source' fehlt.")

    payload = data.get("payload", {})
    if not isinstance(payload, dict):
        raise ProtocolError("Feld 'payload' muss ein Objekt sein.")

    message_id = data.get("message_id")
    timestamp = data.get("timestamp")
    if not isinstance(message_id, str) or not isinstance(timestamp, str):
        raise ProtocolError("Felder 'message_id' und 'timestamp' sind Pflicht.")

    return Message(
        type=message_type,
        source=source,
        payload=payload,
        message_id=message_id,
        timestamp=timestamp,
        schema_version=version,
    )


def require_str(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ProtocolError(f"payload.{key} muss ein nicht leerer Text sein.")
    return value


def require_dict(payload: dict[str, Any], key: str, default=None) -> dict:
    value = payload.get(key, default)
    if not isinstance(value, dict):
        raise ProtocolError(f"payload.{key} muss ein Objekt sein.")
    return value
