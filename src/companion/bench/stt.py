"""Transkriptionsmessung: wie lange braucht Whisper für eine deutsche Aufnahme?

Backends:

- ``whisper.cpp``: ruft das Programm ``whisper-cli`` auf (nativ in Termux
  gebaut, siehe scripts/termux/build-whisper-cpp.sh).
- ``faster-whisper``: Python-Paket (in Debian-proot, Extra ``voice``).

Kennzahl ist der Echtzeitfaktor (RTF) = Rechenzeit / Audiodauer; unter 1 ist
schneller als Echtzeit. Mit ``--reference`` wird die Wortfehlerrate berechnet.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time
import wave
from pathlib import Path
from typing import Any, Protocol

from .common import ThermalLog, stats_dict

log = logging.getLogger(__name__)


class Backend(Protocol):
    name: str

    def load(self) -> None: ...

    def transcribe(self, audio: Path, language: str) -> str: ...


def audio_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wav:
        if wav.getframerate() != 16000 or wav.getnchannels() != 1:
            log.warning(
                "%s: %d Hz, %d Kanäle; Whisper erwartet 16000 Hz mono.",
                path,
                wav.getframerate(),
                wav.getnchannels(),
            )
        return wav.getnframes() / wav.getframerate()


def normalize_words(text: str) -> list[str]:
    return re.findall(r"[\wäöüß]+", text.lower())


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Wortfehlerrate (Levenshtein über Wörter / Wörter der Referenz)."""
    ref = normalize_words(reference)
    hyp = normalize_words(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    previous = list(range(len(hyp) + 1))
    for i, ref_word in enumerate(ref, start=1):
        current = [i] + [0] * len(hyp)
        for j, hyp_word in enumerate(hyp, start=1):
            current[j] = min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (ref_word != hyp_word),
            )
        previous = current
    return previous[-1] / len(ref)


class WhisperCppBackend:
    """whisper.cpp über die Kommandozeile."""

    def __init__(self, binary: str, model: str, threads: int):
        self.binary = binary
        self.model = model
        self.threads = threads
        self.name = f"whisper.cpp/{Path(model).name}"

    def load(self) -> None:
        if not Path(self.model).is_file():
            raise RuntimeError(f"Modelldatei fehlt: {self.model}")

    def transcribe(self, audio: Path, language: str) -> str:
        command = [
            self.binary,
            "-m",
            self.model,
            "-f",
            str(audio),
            "-l",
            language,
            "-t",
            str(self.threads),
            "-nt",  # ohne Zeitstempel
            "-np",  # ohne Fortschrittsausgaben
        ]
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, check=True, timeout=1800
            )
        except FileNotFoundError as error:
            raise RuntimeError(f"whisper.cpp nicht gefunden: {self.binary}") from error
        except subprocess.CalledProcessError as error:
            raise RuntimeError(f"whisper.cpp-Fehler: {error.stderr[-500:]}") from error
        return " ".join(result.stdout.split())


class FasterWhisperBackend:
    """faster-whisper (CTranslate2) auf der CPU."""

    def __init__(self, model: str, threads: int, compute_type: str = "int8"):
        self.model_name = model
        self.threads = threads
        self.compute_type = compute_type
        self.name = f"faster-whisper/{model}/{compute_type}"
        self.model = None

    def load(self) -> None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as error:
            raise RuntimeError(
                "faster-whisper fehlt (in Debian-proot: pip install -e '.[voice]')"
            ) from error
        try:
            self.model = WhisperModel(
                self.model_name,
                device="cpu",
                compute_type=self.compute_type,
                cpu_threads=self.threads,
            )
        except Exception as error:  # Download- oder Formatfehler aus Fremdpaket
            raise RuntimeError(
                f"Modell {self.model_name!r} nicht ladbar: {error}"
            ) from error

    def transcribe(self, audio: Path, language: str) -> str:
        segments, _ = self.model.transcribe(
            str(audio), language=language, beam_size=1, vad_filter=False
        )
        return " ".join(segment.text.strip() for segment in segments)


def measure(
    backend: Backend,
    audio: Path,
    repeats: int,
    language: str = "de",
    reference: str | None = None,
    clock=time.monotonic,
    thermal: ThermalLog | None = None,
) -> dict[str, Any]:
    duration = audio_duration(audio)
    started = clock()
    backend.load()
    load_s = clock() - started

    times: list[float] = []
    text = ""
    for index in range(repeats):
        started = clock()
        text = backend.transcribe(audio, language)
        times.append(clock() - started)
        log.info("Durchlauf %d: %.2f s", index + 1, times[-1])
        if thermal is not None:
            thermal.maybe_sample()

    result: dict[str, Any] = {
        "backend": backend.name,
        "language": language,
        "audio_s": round(duration, 2),
        "load_s": round(load_s, 2),
        "transcribe_s": stats_dict(times),
        # Kennzahl: < 1 schneller als Echtzeit.
        "rtf_p50": round(sorted(times)[len(times) // 2] / duration, 3),
        "text": text,
    }
    if reference:
        result["wer"] = round(word_error_rate(reference, text), 3)
    return result


def build_backend(args) -> Backend:
    threads = args.threads or min(4, os.cpu_count() or 4)
    if args.backend == "whisper.cpp":
        return WhisperCppBackend(args.whisper_cli, args.model, threads)
    return FasterWhisperBackend(args.model, threads, args.compute_type)


def run(args) -> dict[str, Any]:
    reference = None
    if args.reference:
        reference = Path(args.reference).read_text(encoding="utf-8")
    thermal = ThermalLog(interval=30.0)
    thermal.maybe_sample(force=True)
    result = measure(
        build_backend(args),
        Path(args.audio),
        args.repeats,
        args.language,
        reference,
        thermal=thermal,
    )
    thermal.maybe_sample(force=True)
    result["threads"] = args.threads or min(4, os.cpu_count() or 4)
    result["temperatures"] = thermal.samples
    return result
