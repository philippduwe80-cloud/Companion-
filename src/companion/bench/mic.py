"""Mikrofonmessung: kommt der PCM-Strom lückenlos und mit welchem Pegel?

Standard-Quelle ist ``parec`` (PulseAudio). Unter Termux vorher:
``pulseaudio --start --load=module-sles-source --exit-idle-time=-1``.
Nur Standardbibliothek; läuft direkt in Termux.
"""

from __future__ import annotations

import logging
import math
import shlex
import subprocess
import sys
import threading
import time
import wave
from array import array
from pathlib import Path
from typing import Any, BinaryIO

from .common import ThermalLog, stats_dict

log = logging.getLogger(__name__)

SAMPLE_WIDTH = 2  # s16le
MIN_DBFS = -120.0
FULL_SCALE = 32768.0


def default_command(rate: int) -> list[str]:
    return [
        "parec",
        "--format=s16le",
        f"--rate={rate}",
        "--channels=1",
        "--latency-msec=20",
    ]


def to_dbfs(value: float) -> float:
    if value <= 0:
        return MIN_DBFS
    return max(MIN_DBFS, 20 * math.log10(value / FULL_SCALE))


def levels(chunk: bytes) -> tuple[float, float]:
    """RMS und Spitze eines s16le-Blocks in dBFS."""
    samples = array("h")
    samples.frombytes(chunk[: len(chunk) - len(chunk) % SAMPLE_WIDTH])
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return MIN_DBFS, MIN_DBFS
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    peak = max(abs(s) for s in samples)
    return to_dbfs(rms), to_dbfs(peak)


def measure_stream(
    stream: BinaryIO,
    rate: int,
    duration: float,
    chunk_ms: int = 100,
    clock=time.monotonic,
    wav: wave.Wave_write | None = None,
    thermal: ThermalLog | None = None,
) -> dict[str, Any]:
    """Liest ``duration`` Sekunden Audio und misst Takt, Vollständigkeit, Pegel."""
    chunk_bytes = int(rate * chunk_ms / 1000) * SAMPLE_WIDTH
    started = clock()
    last = started
    first_chunk_ms: float | None = None
    intervals: list[float] = []
    rms_values: list[float] = []
    peak_values: list[float] = []
    received = 0

    while clock() - started < duration:
        chunk = stream.read(chunk_bytes)
        now = clock()
        if not chunk:
            log.warning("Audioquelle beendet nach %.1f s", now - started)
            break
        if first_chunk_ms is None:
            first_chunk_ms = (now - started) * 1000
        else:
            intervals.append((now - last) * 1000)
        last = now
        received += len(chunk)
        rms, peak = levels(chunk)
        rms_values.append(rms)
        peak_values.append(peak)
        if wav is not None:
            wav.writeframes(chunk)
        if thermal is not None:
            thermal.maybe_sample()

    elapsed = clock() - started
    audio_seconds = received / SAMPLE_WIDTH / rate
    return {
        "rate": rate,
        "chunk_ms": chunk_ms,
        "elapsed_s": round(elapsed, 2),
        "audio_s": round(audio_seconds, 2),
        # 1.0 = kein Audio verloren; deutlich darunter = Aussetzer/Puffer leer.
        "completeness": round(audio_seconds / elapsed, 3) if elapsed else None,
        "first_chunk_ms": round(first_chunk_ms, 1) if first_chunk_ms else None,
        "chunk_interval_ms": stats_dict(intervals),
        # Intervalle > 2× Sollwert deuten auf Hänger der Quelle.
        "late_chunks": sum(1 for value in intervals if value > 2 * chunk_ms),
        "rms_dbfs": stats_dict(rms_values),
        "peak_dbfs": stats_dict(peak_values),
    }


def run(args) -> dict[str, Any]:
    command = shlex.split(args.command) if args.command else default_command(args.rate)
    log.info("Starte Audioquelle: %s", " ".join(command))
    try:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
    except OSError as error:
        raise RuntimeError(
            f"Audioquelle nicht startbar ({error}). Unter Termux: "
            "pkg install pulseaudio; pulseaudio --start "
            "--load=module-sles-source --exit-idle-time=-1"
        ) from error

    wav = None
    if args.save_wav:
        path = Path(args.save_wav)
        path.parent.mkdir(parents=True, exist_ok=True)
        wav = wave.open(str(path), "wb")
        wav.setnchannels(1)
        wav.setsampwidth(SAMPLE_WIDTH)
        wav.setframerate(args.rate)
        log.warning("Rohaudio wird gespeichert: %s (nach dem Test löschen)", path)

    thermal = ThermalLog(interval=30.0)
    thermal.maybe_sample(force=True)
    # Liefert die Quelle gar nichts, blockiert read(); dann Quelle beenden.
    watchdog = threading.Timer(args.duration + 10, process.kill)
    watchdog.daemon = True
    watchdog.start()
    try:
        result = measure_stream(
            process.stdout,
            args.rate,
            args.duration,
            args.chunk_ms,
            wav=wav,
            thermal=thermal,
        )
    finally:
        watchdog.cancel()
        process.terminate()
        try:
            _, stderr = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            _, stderr = process.communicate()
        if wav is not None:
            wav.close()
    thermal.maybe_sample(force=True)

    if result["audio_s"] == 0:
        message = stderr.decode(errors="replace").strip()
        raise RuntimeError(f"Keine Audiodaten erhalten. Ausgabe der Quelle: {message}")

    result["command"] = command
    result["saved_wav"] = bool(args.save_wav)
    result["temperatures"] = thermal.samples
    return result
