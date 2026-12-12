"""Audioquellen (M1.2): einheitliche Schnittstelle für Mikrofon, Befehl, Datei, Mock.

Alle Quellen liefern 16-bit-PCM (s16le), mono, Standard 16 kHz, in Blöcken
fester Länge (``AudioChunk``). Rohaudio bleibt im Speicher; keine Quelle
schreibt Dateien (CLAUDE.md §8).

Quellen werden über eine Kurzbeschreibung gewählt (``open_audio_source``):

=====================  =====================================================
``parec``              PulseAudio-Standardquelle (Termux: Mikrofon, D8)
``parec:<gerät>``      bestimmte PulseAudio-Quelle
``command:<befehl>``   beliebiger Befehl, der s16le mono auf stdout schreibt
                       (z. B. ffmpeg vom Ton der App „IP Webcam“)
``wav:<pfad>``         WAV-Datei 16 kHz mono (Test/Wiederholung)
``silence``            Stille (Mock)
``tone``               Sinuston im Wechsel mit Stille (Mock für VAD-Tests)
=====================  =====================================================

Nur Standardbibliothek; läuft direkt in Termux.
"""

from __future__ import annotations

import logging
import math
import shlex
import struct
import subprocess
import threading
import time
import wave
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

SAMPLE_WIDTH = 2  # s16le
DEFAULT_RATE = 16000
# Leises Rauschen statt exakter Nullen (≈ −64 dBFS), wie ein echter Raum;
# exakte Nullen gelten als verstummtes Mikrofon.
ROOM_NOISE = 20


class SourceError(RuntimeError):
    """Quelle nicht zu öffnen oder dauerhaft gestört."""


@dataclass(frozen=True, slots=True)
class AudioChunk:
    """Ein Block PCM. ``offset_s`` = Audiozeit seit Öffnen der Quelle."""

    pcm: bytes
    captured_at: datetime
    offset_s: float
    rate: int = DEFAULT_RATE

    @property
    def duration_s(self) -> float:
        return len(self.pcm) / SAMPLE_WIDTH / self.rate


class AudioSource:
    """Basisklasse. Unterklassen implementieren ``_open``, ``_read``, ``_close``.

    ``read`` liefert genau ``chunk_ms`` Audio oder ``None``, wenn die Quelle
    endet. Die Quelle ist ein Kontextmanager.
    """

    name = "audio"

    def __init__(
        self, rate: int = DEFAULT_RATE, now: Callable[[], datetime] | None = None
    ):
        self.rate = rate
        self._now = now or (lambda: datetime.now(UTC))
        self._opened_at: datetime | None = None
        self._received = 0
        self.is_open = False

    # -- öffentliche Schnittstelle ------------------------------------------
    def open(self) -> None:
        if self.is_open:
            return
        self._open()
        self._opened_at = self._now()
        self._received = 0
        self.is_open = True
        log.info("Audioquelle geöffnet: %s", self.name)

    def read(self, chunk_ms: int = 100) -> AudioChunk | None:
        if not self.is_open:
            raise SourceError(f"Quelle nicht geöffnet: {self.name}")
        size = self.chunk_bytes(chunk_ms)
        pcm = self._read(size)
        if not pcm:
            return None
        offset = self._received / SAMPLE_WIDTH / self.rate
        self._received += len(pcm)
        captured = self._opened_at + timedelta(seconds=offset)
        return AudioChunk(
            pcm=pcm, captured_at=captured, offset_s=offset, rate=self.rate
        )

    def chunks(self, chunk_ms: int = 100) -> Iterator[AudioChunk]:
        while (chunk := self.read(chunk_ms)) is not None:
            yield chunk

    def close(self) -> None:
        if self.is_open:
            self.is_open = False
            self._close()
            log.info("Audioquelle geschlossen: %s", self.name)

    def chunk_bytes(self, chunk_ms: int) -> int:
        return int(self.rate * chunk_ms / 1000) * SAMPLE_WIDTH

    def __enter__(self) -> AudioSource:
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- für Unterklassen ----------------------------------------------------
    def _open(self) -> None:
        pass

    def _read(self, size: int) -> bytes:
        raise NotImplementedError

    def _close(self) -> None:
        pass


class CommandAudioSource(AudioSource):
    """Liest s16le mono von stdout eines Befehls (parec, ffmpeg, …)."""

    def __init__(self, command: list[str], rate: int = DEFAULT_RATE, **kwargs):
        super().__init__(rate, **kwargs)
        if not command:
            raise SourceError("Leerer Befehl für die Audioquelle.")
        self.command = command
        self.name = f"command:{Path(command[0]).name}"
        self.process: subprocess.Popen | None = None
        self._stderr = b""

    def _open(self) -> None:
        try:
            self.process = subprocess.Popen(
                self.command, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
        except OSError as error:
            raise SourceError(f"Audioquelle nicht startbar: {error}") from error
        # stderr nebenher lesen, damit der Befehl nie an einer vollen Pipe hängt.
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def _drain_stderr(self) -> None:
        stream = self.process.stderr
        for line in iter(stream.readline, b""):
            self._stderr = (self._stderr + line)[-2000:]

    def _read(self, size: int) -> bytes:
        try:
            data = self.process.stdout.read(size)
        except (OSError, ValueError):  # von close() aus anderem Thread geschlossen
            data = b""
        if len(data) < size and data:
            data = data[: len(data) - len(data) % SAMPLE_WIDTH]
        if not data:
            log.warning("Audioquelle beendet: %s %s", self.name, self.stderr_tail())
        return data

    def stderr_tail(self) -> str:
        return self._stderr.decode(errors="replace").strip()[-500:]

    def _close(self) -> None:
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process.stdout.close()


class ParecSource(CommandAudioSource):
    """PulseAudio-Mikrofon über ``parec`` (Termux: scripts/termux/setup-audio.sh)."""

    def __init__(self, device: str | None = None, rate: int = DEFAULT_RATE, **kwargs):
        command = [
            "parec",
            "--format=s16le",
            f"--rate={rate}",
            "--channels=1",
            "--latency-msec=20",
        ]
        if device:
            command.append(f"--device={device}")
        super().__init__(command, rate, **kwargs)
        self.name = f"parec:{device}" if device else "parec"

    def _open(self) -> None:
        try:
            super()._open()
        except SourceError as error:
            raise SourceError(
                f"{error}. Unter Termux: sh scripts/termux/setup-audio.sh"
            ) from error

    def recover(self, run=subprocess.run) -> None:
        """Mikrofonquelle in PulseAudio neu laden und neu öffnen.

        Android schaltet die Aufnahme nach einem App-Wechsel stumm (nur
        Nullen); Neuladen von ``module-sles-source`` behebt das (M1.1).
        """
        self.close()
        modules = _pactl(run, "list", "short", "modules")
        if "module-sles-source" in modules:
            _pactl(run, "unload-module", "module-sles-source")
        _pactl(run, "load-module", "module-sles-source")
        for line in _pactl(run, "list", "short", "sources").splitlines():
            parts = line.split()
            if len(parts) > 2 and parts[2].startswith("module-sles-source"):
                _pactl(run, "set-default-source", parts[1])
                break
        self.open()

    def release(self, run=subprocess.run) -> None:
        """Mikrofon für Android freigeben (Datenschutz-Schalter, M1.7).

        ``module-sles-source`` hält die Android-Aufnahme offen, auch wenn
        ``parec`` beendet ist; es wird entladen. ``recover`` lädt es wieder.
        """
        self.close()
        if "module-sles-source" in _pactl(run, "list", "short", "modules"):
            _pactl(run, "unload-module", "module-sles-source")
            log.info("module-sles-source entladen, Mikrofon freigegeben")


def _pactl(run, *arguments: str) -> str:
    try:
        result = run(["pactl", *arguments], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as error:
        log.warning("pactl %s fehlgeschlagen: %s", " ".join(arguments), error)
        return ""
    if result.returncode != 0:
        log.warning("pactl %s: %s", " ".join(arguments), result.stderr.strip())
    return result.stdout or ""


class WavFileSource(AudioSource):
    """WAV-Datei (16-bit mono). ``realtime`` liest im Takt der Aufnahme."""

    def __init__(
        self,
        path: str | Path,
        realtime: bool = False,
        loop: bool = False,
        sleep: Callable[[float], None] = time.sleep,
        **kwargs,
    ):
        self.path = Path(path)
        self.realtime = realtime
        self.loop = loop
        self._sleep = sleep
        self._wav: wave.Wave_read | None = None
        rate = self._check()
        super().__init__(rate, **kwargs)
        self.name = f"wav:{self.path.name}"

    def _check(self) -> int:
        try:
            with wave.open(str(self.path), "rb") as wav:
                if wav.getnchannels() != 1 or wav.getsampwidth() != SAMPLE_WIDTH:
                    raise SourceError(f"{self.path}: nur 16-bit mono wird unterstützt.")
                return wav.getframerate()
        except (OSError, EOFError, wave.Error) as error:
            raise SourceError(f"WAV nicht lesbar: {self.path} ({error})") from error

    def _open(self) -> None:
        self._wav = wave.open(str(self.path), "rb")

    def _read(self, size: int) -> bytes:
        data = self._wav.readframes(size // SAMPLE_WIDTH)
        if not data and self.loop:
            self._wav.rewind()
            data = self._wav.readframes(size // SAMPLE_WIDTH)
        if data and self.realtime:
            self._sleep(len(data) / SAMPLE_WIDTH / self.rate)
        return data

    def _close(self) -> None:
        self._wav.close()


class PcmSource(AudioSource):
    """Mock: liest vorgegebene PCM-Bytes (s16le mono) aus dem Speicher."""

    def __init__(
        self, pcm: bytes, rate: int = DEFAULT_RATE, name: str = "pcm", **kwargs
    ):
        super().__init__(rate, **kwargs)
        self.pcm = pcm
        self.name = name
        self._position = 0

    def _open(self) -> None:
        self._position = 0

    def _read(self, size: int) -> bytes:
        data = self.pcm[self._position : self._position + size]
        self._position += len(data)
        return data[: len(data) - len(data) % SAMPLE_WIDTH]


class SyntheticAudioSource(AudioSource):
    """Mock: Stille oder Ton/Stille-Wechsel, optional mit Gesamtdauer.

    ``pattern`` ist eine Folge ``(sekunden, amplitude)``; Amplitude 0 = Stille.
    Ohne ``duration_s`` wiederholt sich das Muster endlos.
    """

    def __init__(
        self,
        pattern: list[tuple[float, int]] | None = None,
        duration_s: float | None = None,
        frequency: float = 220.0,
        rate: int = DEFAULT_RATE,
        name: str = "synthetic",
        realtime: bool = False,
        sleep: Callable[[float], None] = time.sleep,
        **kwargs,
    ):
        super().__init__(rate, **kwargs)
        self.realtime = realtime
        self._sleep = sleep
        self.pattern = pattern or [(1.0, 0)]
        self.duration_s = duration_s
        self.frequency = frequency
        self.name = name
        self._sample = 0
        self._cycle = sum(seconds for seconds, _ in self.pattern)

    def _amplitude(self, t: float) -> int:
        position = t % self._cycle if self._cycle else 0.0
        for seconds, amplitude in self.pattern:
            if position < seconds:
                return amplitude
            position -= seconds
        return 0

    def _read(self, size: int) -> bytes:
        count = size // SAMPLE_WIDTH
        if self.duration_s is not None:
            count = min(count, int(self.duration_s * self.rate) - self._sample)
        if count <= 0:
            return b""
        samples = []
        for i in range(self._sample, self._sample + count):
            t = i / self.rate
            amplitude = self._amplitude(t)
            value = (
                amplitude * math.sin(2 * math.pi * self.frequency * t)
                if amplitude
                else 0
            )
            samples.append(int(value))
        self._sample += count
        if self.realtime:
            self._sleep(count / self.rate)
        return struct.pack(f"<{count}h", *samples)


def open_audio_source(spec: str, rate: int = DEFAULT_RATE) -> AudioSource:
    """Erzeugt eine Quelle aus der Kurzbeschreibung (siehe Moduldoku)."""
    kind, _, argument = spec.partition(":")
    if kind == "parec":
        return ParecSource(argument or None, rate)
    if kind == "command":
        return CommandAudioSource(shlex.split(argument), rate)
    if kind == "wav":
        return WavFileSource(argument, realtime=True)
    if kind == "silence":
        return SyntheticAudioSource(
            [(1.0, ROOM_NOISE)], rate=rate, name="silence", realtime=True
        )
    if kind == "tone":
        # 1 s Ruhe, 1,5 s Ton – grob wie gesprochene Sätze mit Pausen.
        return SyntheticAudioSource(
            [(1.0, ROOM_NOISE), (1.5, 8000)], rate=rate, name="tone", realtime=True
        )
    raise SourceError(
        f"Unbekannte Audioquelle {spec!r} "
        "(parec, parec:<gerät>, command:<befehl>, wav:<pfad>, silence, tone)"
    )
