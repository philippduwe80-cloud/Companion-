"""Internes Ereignisformat des Event-Bus (siehe docs/API.md, Abschnitt Event)."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

EVENT_SCHEMA_VERSION = 1


def utc_now() -> str:
    """Aktueller Zeitpunkt als ISO-8601-Text in UTC."""
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class Event:
    """Unveränderliches Ereignis mit Quelle, Name, Inhalt und Metadaten."""

    source: str
    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    confidence: float | None = None
    event_id: str = field(default_factory=lambda: str(uuid4()))
    created_at: str = field(default_factory=utc_now)
    schema_version: int = EVENT_SCHEMA_VERSION

    def __post_init__(self):
        if not isinstance(self.source, str) or not self.source:
            raise ValueError("Event.source muss ein nicht leerer Text sein.")
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("Event.name muss ein nicht leerer Text sein.")
        if not isinstance(self.payload, dict):
            raise ValueError("Event.payload muss ein dict sein.")
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError("Event.confidence muss zwischen 0 und 1 liegen.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "event_id": self.event_id,
            "created_at": self.created_at,
            "source": self.source,
            "name": self.name,
            "payload": self.payload,
            "confidence": self.confidence,
        }
