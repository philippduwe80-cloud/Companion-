"""Transkription mit whisper.cpp als lokalem Dienst (``whisper-server``, D11).

Das Modell bleibt geladen; Äußerungen gehen als WAV im Speicher per HTTP an
127.0.0.1, es entsteht keine Audiodatei. Der Encoder-Kontext wird an die
Länge angepasst (``audio_ctx``), sonst kostet jede Äußerung ein volles
30-s-Fenster. Nur Standardbibliothek.
"""

from __future__ import annotations

import io
import json
import logging
import math
import re
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import wave
from pathlib import Path

from .levels import SAMPLE_WIDTH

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


def wav_bytes(pcm: bytes, rate: int = RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(SAMPLE_WIDTH)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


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
