"""Pegel von PCM-Blöcken (s16le mono). Nur Standardbibliothek."""

from __future__ import annotations

import math
import sys
from array import array

SAMPLE_WIDTH = 2  # s16le
MIN_DBFS = -120.0
FULL_SCALE = 32768.0


def to_dbfs(value: float) -> float:
    if value <= 0:
        return MIN_DBFS
    return max(MIN_DBFS, 20 * math.log10(value / FULL_SCALE))


def _samples(chunk: bytes) -> array:
    samples = array("h")
    samples.frombytes(chunk[: len(chunk) - len(chunk) % SAMPLE_WIDTH])
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def levels(chunk: bytes) -> tuple[float, float]:
    """RMS und Spitze eines s16le-Blocks in dBFS."""
    samples = _samples(chunk)
    if not samples:
        return MIN_DBFS, MIN_DBFS
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    peak = max(abs(s) for s in samples)
    return to_dbfs(rms), to_dbfs(peak)


def is_digital_silence(chunk: bytes) -> bool:
    """Nur exakte Nullen: ein echtes Mikrofon rauscht immer etwas.

    Unter Android liefert eine stummgeschaltete Aufnahme genau das (z. B. nach
    einem App-Wechsel, docs/reports/M1.1-messungen.md).
    """
    return not any(chunk)
