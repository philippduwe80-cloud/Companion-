"""Schemata für Audio- und Sprachdaten (M1, siehe docs/API.md).

Rohaudio wird nie übertragen oder gespeichert, nur diese Auswertungen.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from companion.core.sensor_schema import (
    SchemaError,
    SensorData,
    check_bool,
    check_number,
    check_str,
    check_timestamp,
    sensor_event,
)

# dBFS: 0 = Vollaussteuerung, Stille liegt weit darunter.
MIN_DBFS = -120.0


@sensor_event("audio.level")
@dataclass(frozen=True, kw_only=True)
class AudioLevel(SensorData):
    """Pegel eines Zeitfensters."""

    rms_dbfs: float
    peak_dbfs: float
    window_ms: float

    def validate(self) -> None:
        check_number(self.rms_dbfs, "rms_dbfs", MIN_DBFS, 0.0)
        check_number(self.peak_dbfs, "peak_dbfs", MIN_DBFS, 0.0)
        check_number(self.window_ms, "window_ms", 1.0, 60_000.0)
        if self.rms_dbfs > self.peak_dbfs:
            raise SchemaError("rms_dbfs darf nicht über peak_dbfs liegen.")


@sensor_event("audio.vad")
@dataclass(frozen=True, kw_only=True)
class VoiceActivity(SensorData):
    """Wechsel der Sprachaktivität (Beginn oder Ende einer Äußerung).

    ``captured_at`` ist der Zeitpunkt des Wechsels. Beim Ende gibt
    ``duration_s`` die Länge der Äußerung an.
    """

    active: bool
    duration_s: float | None = None

    def validate(self) -> None:
        check_bool(self.active, "active")
        if self.duration_s is not None:
            if self.active:
                raise SchemaError("duration_s gibt es nur beim Ende (active=false).")
            check_number(self.duration_s, "duration_s", 0.0)


@sensor_event("speech.transcript")
@dataclass(frozen=True, kw_only=True)
class Transcript(SensorData):
    """Transkript einer Äußerung. ``captured_at`` = Beginn der Äußerung."""

    text: str
    language: str
    ended_at: str
    model: str
    processing_s: float

    def validate(self) -> None:
        if not isinstance(self.text, str):
            raise SchemaError("text muss ein Text sein.")
        check_str(self.language, "language")
        check_timestamp(self.ended_at, "ended_at")
        check_str(self.model, "model")
        check_number(self.processing_s, "processing_s", 0.0)
        if datetime.fromisoformat(self.ended_at) < datetime.fromisoformat(
            self.captured_at
        ):
            raise SchemaError("ended_at liegt vor captured_at.")
