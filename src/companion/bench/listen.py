"""Live-Spracherkennung: Mikrofon → Sprachabschnitte → Whisper, im Betrieb gemessen.

Ablauf (wie später im Sprachmodul):

1. ``parec`` liefert 16 kHz mono s16le in Blöcken (Standard 50 ms).
2. Ein Energie-VAD (Pegel über gleitendem Grundrauschen) schneidet
   Äußerungen heraus (mit Vorlauf, Nachlauf und Höchstlänge).
3. Ein Arbeits-Thread transkribiert jede Äußerung, während die Aufnahme
   weiterläuft. Standard ist ``whisper-server`` (whisper.cpp), das das Modell
   einmal lädt; die Äußerung geht als WAV im Speicher per HTTP an
   127.0.0.1, es entsteht keine Audiodatei.

Gemessen werden Aufnahme (Vollständigkeit, Hänger), Rechenzeit und
Echtzeitfaktor je Äußerung, Latenz (Ende der Äußerung → Text da) und ob die
Auswertung hinterherkommt (Warteschlange, verworfene Äußerungen).
Nur Standardbibliothek; läuft direkt in Termux.
"""

from __future__ import annotations

import io
import json
import logging
import math
import os
import queue
import re
import shlex
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO, Protocol

from companion.core.sensor_schema import SchemaError
from companion.voice.schema import Transcript

from .common import ThermalLog, stats_dict
from .mic import SAMPLE_WIDTH, default_command, levels
from .stt import FasterWhisperBackend, WhisperCppBackend, word_error_rate

log = logging.getLogger(__name__)

RATE = 16000
GAP_S = 0.3  # Stille zwischen zusammengefassten Äußerungen
# Whisper-Encoder: 1500 Positionen = 30 s, also 50 je Sekunde.
CTX_PER_S = 50
CTX_MARGIN = 128
CTX_MIN = 256
CTX_MAX = 1500
# Geräuschbeschreibungen statt Sprache, z. B. "*Klingeln*", "[Musik]", "(Lachen)".
_NON_SPEECH = re.compile(r"^(\s*([*\[(♪].*?[*\])♪]|[.…,!?♪-]+)\s*)*$")


def audio_ctx_for(seconds: float) -> int:
    """Encoder-Kontext passend zur Länge statt immer 30 s (spart Rechenzeit)."""
    needed = math.ceil(seconds * CTX_PER_S) + CTX_MARGIN
    return max(CTX_MIN, min(CTX_MAX, needed))


def is_non_speech(text: str) -> bool:
    """Leer oder nur Geräuschbeschreibungen/Satzzeichen."""
    return bool(_NON_SPEECH.match(text))


# --- Sprachabschnitte (VAD) -------------------------------------------------


@dataclass
class Utterance:
    """Eine herausgeschnittene Äußerung (Rohaudio nur im Speicher)."""

    index: int
    pcm: bytes
    start_s: float  # relativ zum Messbeginn
    end_s: float
    started_at: datetime
    ended_at: datetime
    queued_at: float = 0.0  # monotone Uhr
    peak_rms_dbfs: float = -120.0

    @property
    def audio_s(self) -> float:
        return len(self.pcm) / SAMPLE_WIDTH / RATE


@dataclass
class EnergyVad:
    """Einfacher Energie-VAD mit gleitendem Grundrauschen.

    Sprache, wenn der RMS-Pegel ``margin_db`` über dem Grundrauschen und über
    ``min_speech_dbfs`` liegt. Beginn nach ``start_ms`` Sprache, Ende nach
    ``hangover_ms`` Stille; ``preroll_ms`` vor dem Beginn wird mitgenommen.
    Platzhalter bis zur Modellwahl (Silero VAD braucht onnxruntime, D7).
    """

    chunk_ms: int = 50
    margin_db: float = 12.0
    min_speech_dbfs: float = -50.0
    start_ms: int = 150
    hangover_ms: int = 700
    preroll_ms: int = 300
    min_utterance_ms: int = 400
    max_utterance_s: float = 20.0
    noise_dbfs: float = -60.0
    _buffer: list[bytes] = field(default_factory=list)
    _preroll: list[bytes] = field(default_factory=list)
    _speech_run: int = 0
    _silence_run: int = 0
    _active: bool = False
    _start_s: float = 0.0
    _peak: float = -120.0

    def threshold(self) -> float:
        return max(self.noise_dbfs + self.margin_db, self.min_speech_dbfs)

    def feed(self, chunk: bytes, rms: float, t_s: float):
        """Verarbeitet einen Block; gibt eine fertige Äußerung zurück oder None.

        ``t_s`` ist das Ende des Blocks relativ zum Messbeginn (Audiozeit).
        Rückgabe: ``(pcm, start_s, end_s, peak_rms)`` oder ``None``.
        """
        speech = rms >= self.threshold()
        if not self._active:
            if not speech:
                # Grundrauschen nur in Pausen nachführen (langsam).
                self.noise_dbfs += 0.05 * (rms - self.noise_dbfs)
            self._preroll.append(chunk)
            keep = max(1, self.preroll_ms // self.chunk_ms) + self._speech_run + 1
            del self._preroll[:-keep]
            self._speech_run = self._speech_run + 1 if speech else 0
            if self._speech_run * self.chunk_ms >= self.start_ms:
                self._active = True
                self._buffer = list(self._preroll)
                self._preroll = []
                self._start_s = t_s - len(self._buffer) * self.chunk_ms / 1000
                self._silence_run = 0
                self._peak = rms
            return None

        self._buffer.append(chunk)
        self._peak = max(self._peak, rms)
        self._silence_run = 0 if speech else self._silence_run + 1
        length_s = len(self._buffer) * self.chunk_ms / 1000
        if (
            self._silence_run * self.chunk_ms >= self.hangover_ms
            or length_s >= self.max_utterance_s
        ):
            return self._finish(t_s)
        return None

    def flush(self, t_s: float):
        """Am Ende der Messung eine laufende Äußerung abschließen."""
        return self._finish(t_s) if self._active else None

    def _finish(self, t_s: float):
        pcm = b"".join(self._buffer)
        start_s, peak = self._start_s, self._peak
        self._active = False
        self._buffer = []
        self._speech_run = 0
        self._silence_run = 0
        if len(pcm) / SAMPLE_WIDTH / RATE * 1000 < self.min_utterance_ms:
            return None
        return pcm, start_s, t_s, peak


def wav_bytes(pcm: bytes, rate: int = RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(SAMPLE_WIDTH)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


# --- Transkription ----------------------------------------------------------


class LiveBackend(Protocol):
    name: str

    def load(self) -> None: ...

    def transcribe_pcm(self, pcm: bytes, language: str) -> str: ...

    def close(self) -> None: ...


class WhisperServerBackend:
    """whisper.cpp als lokaler HTTP-Dienst (Modell bleibt geladen)."""

    def __init__(
        self,
        binary: str,
        model: str,
        threads: int,
        language: str,
        port: int = 8178,
        start_timeout: float = 120.0,
        auto_ctx: bool = True,
        suppress_non_speech: bool = True,
    ):
        self.binary = binary
        self.model = model
        self.threads = threads
        self.language = language
        self.port = port
        self.start_timeout = start_timeout
        self.auto_ctx = auto_ctx
        self.suppress_non_speech = suppress_non_speech
        self.name = f"whisper-server/{Path(model).name}"
        self.url = f"http://127.0.0.1:{port}/inference"
        self.process: subprocess.Popen | None = None
        self._log = None

    def command(self) -> list[str]:
        extra = ["-sns"] if self.suppress_non_speech else []
        return [
            self.binary,
            "-m",
            self.model,
            "-l",
            self.language,
            "-t",
            str(self.threads),
            "-nt",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            *extra,
        ]

    def load(self) -> None:
        if not Path(self.model).is_file():
            raise RuntimeError(f"Modelldatei fehlt: {self.model}")
        if _port_open(self.port):
            raise RuntimeError(
                f"Port {self.port} ist schon belegt (läuft noch ein whisper-server?)."
            )
        self._log = tempfile.TemporaryFile()
        try:
            self.process = subprocess.Popen(
                self.command(), stdout=self._log, stderr=subprocess.STDOUT
            )
        except OSError as error:
            raise RuntimeError(
                f"whisper-server nicht startbar ({error}). Bauen mit "
                "sh scripts/termux/build-whisper-cpp.sh"
            ) from error
        deadline = time.monotonic() + self.start_timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"whisper-server beendet: {self._tail()}")
            if _port_open(self.port):
                return
            time.sleep(0.2)
        raise RuntimeError(f"whisper-server nicht bereit nach {self.start_timeout} s")

    def transcribe_pcm(self, pcm: bytes, language: str) -> str:
        fields = {"temperature": "0.0", "response_format": "json"}
        if self.auto_ctx:
            seconds = len(pcm) / SAMPLE_WIDTH / RATE
            fields["audio_ctx"] = str(audio_ctx_for(seconds))
        body, content_type = multipart(
            fields,
            ("file", "utterance.wav", wav_bytes(pcm)),
        )
        request = urllib.request.Request(
            self.url, data=body, headers={"Content-Type": content_type}
        )
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                answer = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as error:
            raise RuntimeError(
                f"whisper-server-Anfrage fehlgeschlagen: {error}"
            ) from error
        if "error" in answer:
            raise RuntimeError(f"whisper-server: {answer['error']}")
        return " ".join(str(answer.get("text", "")).split())

    def _tail(self) -> str:
        if self._log is None:
            return ""
        self._log.seek(0)
        return self._log.read().decode(errors="replace")[-500:]

    def close(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        if self._log is not None:
            self._log.close()
            self._log = None


class FileBackend:
    """Hülle um die Datei-Backends aus ``stt`` (whisper-cli, faster-whisper).

    Die Äußerung liegt nur für die Dauer der Transkription als temporäre
    WAV-Datei vor und wird danach sofort gelöscht.
    """

    def __init__(self, backend):
        self.backend = backend
        self.name = backend.name

    def load(self) -> None:
        self.backend.load()

    def transcribe_pcm(self, pcm: bytes, language: str) -> str:
        handle, name = tempfile.mkstemp(suffix=".wav")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(wav_bytes(pcm))
            return self.backend.transcribe(Path(name), language)
        finally:
            os.unlink(name)

    def close(self) -> None:
        pass


def multipart(fields: dict[str, str], file: tuple[str, str, bytes]):
    boundary = uuid.uuid4().hex
    parts = []
    for key, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'
            f"{value}\r\n".encode()
        )
    name, filename, data = file
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
        f'filename="{filename}"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
        + data
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.2)
        return probe.connect_ex(("127.0.0.1", port)) == 0


# --- Messung ----------------------------------------------------------------


class Transcriber(threading.Thread):
    """Arbeits-Thread: transkribiert Äußerungen aus der Warteschlange."""

    def __init__(
        self,
        backend: LiveBackend,
        language: str,
        queue_size: int = 8,
        clock=time.monotonic,
        on_result=None,
        coalesce: bool = True,
    ):
        super().__init__(name="transcriber", daemon=True)
        self.backend = backend
        self.language = language
        self.queue: queue.Queue[Utterance | None] = queue.Queue(queue_size)
        self.clock = clock
        self.on_result = on_result
        self.results: list[dict[str, Any]] = []
        self.dropped = 0
        self.errors = 0
        self.schema_errors = 0
        self.max_backlog = 0
        self.non_speech = 0
        self.coalesce = coalesce

    def submit(self, utterance: Utterance) -> None:
        utterance.queued_at = self.clock()
        try:
            self.queue.put_nowait(utterance)
        except queue.Full:
            self.dropped += 1
            log.warning("Auswertung kommt nicht hinterher: Äußerung verworfen")
            return
        self.max_backlog = max(self.max_backlog, self.queue.qsize())

    def stop(self) -> None:
        self.queue.put(None)

    def _next_batch(self) -> tuple[list[Utterance], bool]:
        """Wartet auf eine Äußerung und nimmt alle schon wartenden mit.

        Liegt ein Rückstau vor, wird er in einer Anfrage erledigt statt
        einzeln (jede Anfrage kostet eine feste Grundzeit).
        Rückgabe: (Äußerungen, Ende erreicht).
        """
        first = self.queue.get()
        if first is None:
            return [], True
        batch = [first]
        while self.coalesce:
            try:
                item = self.queue.get_nowait()
            except queue.Empty:
                break
            if item is None:
                return batch, True
            batch.append(item)
        return batch, False

    def run(self) -> None:
        finished = False
        while not finished:
            batch, finished = self._next_batch()
            if batch:
                self._process(batch)

    def _process(self, batch: list[Utterance]) -> None:
        gap = b"\0" * int(RATE * GAP_S) * SAMPLE_WIDTH
        pcm = gap.join(u.pcm for u in batch)
        first, last = batch[0], batch[-1]
        audio_s = sum(u.end_s - u.start_s for u in batch)
        started = self.clock()
        try:
            text = self.backend.transcribe_pcm(pcm, self.language)
        except RuntimeError as error:
            self.errors += 1
            log.error("Transkription fehlgeschlagen: %s", error)
            return
        finally:
            pcm = b""
            for utterance in batch:
                utterance.pcm = b""  # Rohaudio sofort verwerfen
        done = self.clock()
        processing = done - started
        non_speech = is_non_speech(text)
        if non_speech:
            self.non_speech += 1
            text = ""
        record = {
            "index": first.index,
            "merged": len(batch),
            "start_s": round(first.start_s, 2),
            "audio_s": round(audio_s, 2),
            "processing_s": round(processing, 3),
            "rtf": round(processing / max(audio_s, 1e-6), 3),
            "wait_s": round(started - first.queued_at, 3),
            "latency_s": round(done - first.queued_at, 3),
            # Latenz der letzten Äußerung im Stapel (Ende Sprechen → Text).
            "latency_last_s": round(done - last.queued_at, 3),
            "peak_rms_dbfs": round(max(u.peak_rms_dbfs for u in batch), 1),
            "non_speech": non_speech,
            "text": text,
        }
        try:
            Transcript(
                sensor="bench/microphone",
                captured_at=first.started_at.isoformat(),
                text=text,
                language=self.language,
                ended_at=last.ended_at.isoformat(),
                model=self.backend.name,
                processing_s=round(processing, 3),
            )
        except SchemaError as error:
            self.schema_errors += 1
            log.warning("Transkript passt nicht zum Schema: %s", error)
        self.results.append(record)
        if self.on_result is not None:
            self.on_result(record)


def measure(
    stream: BinaryIO,
    transcriber: Transcriber,
    duration: float,
    vad: EnergyVad,
    clock=time.monotonic,
    now=lambda: datetime.now(UTC),
    thermal: ThermalLog | None = None,
    drain_timeout: float = 120.0,
) -> dict[str, Any]:
    """Liest ``duration`` Sekunden Audio, schneidet Äußerungen, wertet live aus."""
    chunk_bytes = int(RATE * vad.chunk_ms / 1000) * SAMPLE_WIDTH
    started = clock()
    wall_start = now()
    last = started
    intervals: list[float] = []
    received = 0
    first_chunk_s = None
    count = 0
    speech_s = 0.0

    def submit(cut) -> None:
        nonlocal count, speech_s
        pcm, start_s, end_s, peak = cut
        count += 1
        speech_s += end_s - start_s
        log.info(
            "Äußerung %d: %.1f s (%.1f–%.1f s)", count, end_s - start_s, start_s, end_s
        )
        transcriber.submit(
            Utterance(
                index=count,
                pcm=pcm,
                start_s=start_s,
                end_s=end_s,
                started_at=wall_start + timedelta(seconds=start_s),
                ended_at=wall_start + timedelta(seconds=end_s),
                peak_rms_dbfs=peak,
            )
        )

    while clock() - started < duration:
        chunk = stream.read(chunk_bytes)
        current = clock()
        if not chunk:
            log.warning("Audioquelle beendet nach %.1f s", current - started)
            break
        if received:
            intervals.append((current - last) * 1000)
        else:
            first_chunk_s = current - started
        last = current
        received += len(chunk)
        rms, _ = levels(chunk)
        cut = vad.feed(chunk, rms, received / SAMPLE_WIDTH / RATE)
        if cut is not None:
            submit(cut)
        if thermal is not None:
            thermal.maybe_sample()

    cut = vad.flush(received / SAMPLE_WIDTH / RATE)
    if cut is not None:
        submit(cut)
    capture_elapsed = clock() - started
    transcriber.stop()
    transcriber.join(drain_timeout)
    pending = transcriber.queue.qsize() if transcriber.is_alive() else 0

    results = sorted(transcriber.results, key=lambda r: r["index"])
    audio_seconds = received / SAMPLE_WIDTH / RATE
    return {
        "backend": transcriber.backend.name,
        "language": transcriber.language,
        "elapsed_s": round(capture_elapsed, 2),
        "audio_s": round(audio_seconds, 2),
        "completeness": (
            round(audio_seconds / capture_elapsed, 3) if capture_elapsed else None
        ),
        "late_chunks": sum(1 for value in intervals if value > 2 * vad.chunk_ms),
        # Wartezeit bis zum ersten Ton und längste Lücke (Hänger der Quelle).
        "first_chunk_s": round(first_chunk_s, 2) if first_chunk_s else None,
        "max_gap_ms": round(max(intervals), 1) if intervals else None,
        "noise_dbfs": round(vad.noise_dbfs, 1),
        "utterances": count,
        "speech_s": round(speech_s, 2),
        "transcribed": sum(r["merged"] for r in results),
        "dropped": transcriber.dropped,
        "errors": transcriber.errors,
        "pending_at_end": pending,
        "max_backlog": transcriber.max_backlog,
        "processing_s": stats_dict([r["processing_s"] for r in results]),
        "rtf": stats_dict([r["rtf"] for r in results], 3),
        "latency_s": stats_dict([r["latency_s"] for r in results]),
        "non_speech": transcriber.non_speech,
        "batches": len(results),
        "latency_last_s": stats_dict([r["latency_last_s"] for r in results]),
        "schema_errors": transcriber.schema_errors,
        "transcripts": results,
    }


class TranscriptLog:
    """Schreibt je Äußerung eine Zeile nach ``listen-<zeit>/protocol.jsonl``."""

    def __init__(self, out_dir: Path):
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        self.directory = out_dir / f"listen-{stamp}"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "protocol.jsonl"
        self._file = self.path.open("a", encoding="utf-8")
        self._lock = threading.Lock()

    def __call__(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._file.write(json.dumps(record, ensure_ascii=False) + "\n")
            self._file.flush()

    def close(self) -> None:
        self._file.close()


def build_backend(args) -> LiveBackend:
    threads = args.threads or min(4, os.cpu_count() or 4)
    if args.backend == "whisper-server":
        return WhisperServerBackend(
            args.whisper_server,
            args.model,
            threads,
            args.language,
            args.port,
            auto_ctx=not args.full_ctx,
        )
    if args.backend == "whisper.cpp":
        return FileBackend(WhisperCppBackend(args.whisper_cli, args.model, threads))
    return FileBackend(FasterWhisperBackend(args.model, threads, args.compute_type))


def run(args) -> dict[str, Any]:
    reference = None
    if args.reference:
        reference = Path(args.reference).read_text(encoding="utf-8")
    backend = build_backend(args)
    log.info("Lade Modell (%s) …", backend.name)
    started = time.monotonic()
    backend.load()
    load_s = time.monotonic() - started
    log.info("Modell bereit nach %.1f s. Sprich jetzt.", load_s)

    protocol = TranscriptLog(Path(args.out)) if args.protocol else None

    def on_result(record: dict[str, Any]) -> None:
        log.info(
            "→ [%d%s] %.1f s Audio, %.2f s Rechenzeit (RTF %.2f), Latenz %.2f s: %s",
            record["index"],
            f"+{record['merged'] - 1}" if record["merged"] > 1 else "",
            record["audio_s"],
            record["processing_s"],
            record["rtf"],
            record["latency_s"],
            record["text"] or ("(Geräusch)" if record["non_speech"] else "(leer)"),
        )
        if protocol is not None:
            protocol(record)

    transcriber = Transcriber(
        backend, args.language, on_result=on_result, coalesce=not args.no_coalesce
    )
    vad = EnergyVad(chunk_ms=args.chunk_ms, margin_db=args.margin_db)
    command = shlex.split(args.command) if args.command else default_command(RATE)
    thermal = ThermalLog(interval=30.0)
    thermal.maybe_sample(force=True)
    process = None
    try:
        try:
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
        except OSError as error:
            raise RuntimeError(
                f"Audioquelle nicht startbar ({error}). Unter Termux: "
                "sh scripts/termux/setup-audio.sh"
            ) from error
        watchdog = threading.Timer(args.duration + 10, process.kill)
        watchdog.daemon = True
        watchdog.start()
        transcriber.start()
        try:
            result = measure(
                process.stdout, transcriber, args.duration, vad, thermal=thermal
            )
        finally:
            watchdog.cancel()
    finally:
        if process is not None:
            process.terminate()
            try:
                process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
        if transcriber.is_alive():
            transcriber.stop()
            transcriber.join(5)
        backend.close()
        if protocol is not None:
            protocol.close()
    thermal.maybe_sample(force=True)

    if result["audio_s"] == 0:
        raise RuntimeError("Keine Audiodaten erhalten (Mikrofon-Berechtigung?).")

    result["load_s"] = round(load_s, 2)
    result["threads"] = args.threads or min(4, os.cpu_count() or 4)
    if reference:
        spoken = " ".join(r["text"] for r in result["transcripts"])
        result["wer"] = round(word_error_rate(reference, spoken), 3)
    if protocol is not None:
        result["protocol"] = str(protocol.path)
    else:
        # Ohne --protocol keine Texte im Ergebnis (nur Kennzahlen).
        result["transcripts"] = [
            {k: v for k, v in r.items() if k != "text"} for r in result["transcripts"]
        ]
    result["temperatures"] = thermal.samples
    return result
