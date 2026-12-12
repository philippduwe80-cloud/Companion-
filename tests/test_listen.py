"""Tests der Live-Spracherkennung (ohne Mikrofon und ohne Whisper-Modell)."""

from __future__ import annotations

import io
import json
import math
import struct
import sys
import textwrap

import pytest

from companion.bench import __main__ as cli
from companion.bench import listen
from companion.bench.mic import levels
from companion.voice.sources import PcmSource

CHUNK = 800  # 50 ms bei 16 kHz


def tone(ms: int, amplitude: int = 8000) -> bytes:
    n = 16 * ms
    return struct.pack(f"<{n}h", *(int(amplitude * math.sin(i / 5)) for i in range(n)))


def silence(ms: int, amplitude: int = 30) -> bytes:
    n = 16 * ms
    return struct.pack(
        f"<{n}h", *((amplitude if i % 2 else -amplitude) for i in range(n))
    )


def feed_all(vad: listen.EnergyVad, audio: bytes):
    cuts = []
    received = 0
    for offset in range(0, len(audio), CHUNK * 2):
        chunk = audio[offset : offset + CHUNK * 2]
        received += len(chunk)
        rms, _ = levels(chunk)
        cut = vad.feed(chunk, rms, received / 2 / 16000)
        if cut:
            cuts.append(cut)
    end = vad.flush(received / 2 / 16000)
    if end:
        cuts.append(end)
    return cuts


def test_vad_cuts_two_utterances_with_preroll():
    audio = silence(1000) + tone(1500) + silence(1000) + tone(800) + silence(1000)
    cuts = feed_all(listen.EnergyVad(), audio)
    assert len(cuts) == 2
    pcm, start_s, end_s, peak = cuts[0]
    # Beginn mit Vorlauf vor 1,0 s, Ende nach Nachlauf (0,7 s Stille).
    assert 0.6 <= start_s <= 1.0
    assert 3.0 <= end_s <= 3.4
    assert len(pcm) / 2 / 16000 == pytest.approx(end_s - start_s, abs=0.06)
    assert peak > -20


def test_vad_ignores_short_clicks_and_noise():
    audio = silence(1000) + tone(100) + silence(2000)
    assert feed_all(listen.EnergyVad(), audio) == []


def test_vad_splits_long_speech_and_flushes_at_end():
    cuts = feed_all(listen.EnergyVad(max_utterance_s=2.0), silence(500) + tone(5000))
    assert len(cuts) == 3
    assert all(c[2] - c[1] <= 2.05 for c in cuts)


def test_wav_bytes_roundtrip():
    import wave

    data = listen.wav_bytes(tone(100))
    with wave.open(io.BytesIO(data)) as wav:
        assert wav.getframerate() == 16000
        assert wav.getnframes() == 1600


def test_multipart_contains_fields_and_file():
    body, content_type = listen.multipart({"a": "1"}, ("file", "x.wav", b"RIFF"))
    boundary = content_type.split("boundary=")[1]
    assert body.startswith(f"--{boundary}".encode())
    assert b'name="a"\r\n\r\n1\r\n' in body
    assert b'filename="x.wav"' in body and b"RIFF" in body
    assert body.endswith(f"--{boundary}--\r\n".encode())


class FakeBackend:
    name = "fake"

    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def load(self):
        pass

    def transcribe_pcm(self, pcm, language):
        self.calls += 1
        if self.fail:
            raise RuntimeError("kaputt")
        return f"äußerung {self.calls} mit {len(pcm) // 32} ms"

    def close(self):
        pass


def test_measure_transcribes_live_and_reports():
    audio = silence(1000) + tone(1500) + silence(1000) + tone(800) + silence(1000)
    seen = []
    transcriber = listen.Transcriber(
        FakeBackend(), "de", on_result=seen.append, coalesce=False
    )
    transcriber.start()
    source = PcmSource(audio)
    source.open()
    result = listen.measure(source, transcriber, duration=60, vad=listen.EnergyVad())
    assert result["utterances"] == 2
    assert result["transcribed"] == 2
    assert result["dropped"] == 0 and result["errors"] == 0
    assert result["schema_errors"] == 0
    assert result["rtf"]["count"] == 2
    assert result["audio_s"] == pytest.approx(5.3, abs=0.01)
    assert [r["text"].split()[1] for r in result["transcripts"]] == ["1", "2"]
    assert len(seen) == 2


def test_measure_counts_backend_errors():
    audio = silence(1000) + tone(1500) + silence(1000)
    transcriber = listen.Transcriber(FakeBackend(fail=True), "de")
    transcriber.start()
    source = PcmSource(audio)
    source.open()
    result = listen.measure(source, transcriber, duration=60, vad=listen.EnergyVad())
    assert result["utterances"] == 1
    assert result["errors"] == 1 and result["transcribed"] == 0


def test_transcriber_drops_when_queue_full():
    transcriber = listen.Transcriber(FakeBackend(), "de", queue_size=1)
    # Nicht gestartet: die Warteschlange läuft voll.
    from datetime import UTC, datetime

    def utterance(i):
        now = datetime.now(UTC)
        return listen.Utterance(i, b"\0\0" * 1600, 0.0, 0.1, now, now)

    transcriber.submit(utterance(1))
    transcriber.submit(utterance(2))
    assert transcriber.dropped == 1
    assert transcriber.max_backlog == 1


def test_file_backend_deletes_temp_file(tmp_path):
    seen = {}

    class Inner:
        name = "inner"

        def load(self):
            pass

        def transcribe(self, path, language):
            seen["path"] = path
            assert path.is_file()
            return "ok"

    backend = listen.FileBackend(Inner())
    assert backend.transcribe_pcm(tone(100), "de") == "ok"
    assert not seen["path"].exists()


FAKE_SERVER = textwrap.dedent(
    """
    import http.server, json, sys
    port = int(sys.argv[sys.argv.index("--port") + 1])
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            ok = (
                b"RIFF" in body
                and b'name="response_format"' in body
                and b'name="audio_ctx"' in body
                and "-sns" in sys.argv
            )
            answer = {"text": " hallo  welt "} if ok else {"error": "kaputt"}
            data = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def log_message(self, *args):
            pass
    http.server.HTTPServer(("127.0.0.1", port), Handler).serve_forever()
    """
)


@pytest.fixture
def fake_server(tmp_path):
    script = tmp_path / "server.py"
    script.write_text(FAKE_SERVER)
    binary = tmp_path / "whisper-server"
    binary.write_text(f'#!/bin/sh\nexec {sys.executable} {script} "$@"\n')
    binary.chmod(0o755)
    model = tmp_path / "ggml-test.bin"
    model.write_bytes(b"x")
    return binary, model


def free_port() -> int:
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_whisper_server_backend(fake_server):
    binary, model = fake_server
    backend = listen.WhisperServerBackend(
        str(binary), str(model), 2, "de", port=free_port(), start_timeout=20
    )
    backend.load()
    try:
        assert backend.transcribe_pcm(tone(200), "de") == "hallo welt"
    finally:
        backend.close()
    assert backend.process.poll() is not None


def test_whisper_server_backend_missing_model(tmp_path):
    backend = listen.WhisperServerBackend("x", str(tmp_path / "fehlt.bin"), 2, "de")
    with pytest.raises(RuntimeError, match="Modelldatei fehlt"):
        backend.load()


def test_listen_cli_end_to_end(tmp_path, fake_server):
    binary, model = fake_server
    audio = tmp_path / "audio.raw"
    audio.write_bytes(silence(1000) + tone(1500) + silence(1000))
    reference = tmp_path / "ref.txt"
    reference.write_text("Hallo Welt")
    out = tmp_path / "out"
    code = cli.main(
        [
            "--out",
            str(out),
            "listen",
            "--command",
            f"cat {audio}",
            "--whisper-server",
            str(binary),
            "--model",
            str(model),
            "--port",
            str(free_port()),
            "--reference",
            str(reference),
            "--protocol",
        ]
    )
    assert code == 0
    result = json.loads(next(out.glob("listen-*.json")).read_text())
    assert result["utterances"] == 1
    assert result["transcripts"][0]["text"] == "hallo welt"
    assert result["wer"] == 0.0
    lines = (next(out.glob("listen-*/protocol.jsonl"))).read_text().splitlines()
    assert json.loads(lines[0])["text"] == "hallo welt"


def test_listen_cli_without_protocol_keeps_no_text(tmp_path, fake_server):
    binary, model = fake_server
    audio = tmp_path / "audio.raw"
    audio.write_bytes(silence(1000) + tone(1500) + silence(1000))
    out = tmp_path / "out"
    code = cli.main(
        [
            "--out",
            str(out),
            "listen",
            "--command",
            f"cat {audio}",
            "--whisper-server",
            str(binary),
            "--model",
            str(model),
            "--port",
            str(free_port()),
        ]
    )
    assert code == 0
    result = json.loads(next(out.glob("listen-*.json")).read_text())
    assert "text" not in result["transcripts"][0]
    assert not [p for p in out.glob("listen-*") if p.is_dir()]


def test_audio_ctx_scales_with_length():
    assert listen.audio_ctx_for(1.5) == listen.CTX_MIN
    assert listen.audio_ctx_for(10.0) == 10 * 50 + listen.CTX_MARGIN
    assert listen.audio_ctx_for(40.0) == listen.CTX_MAX


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", True),
        ("*Klingeln*", True),
        ("* Musik *", True),
        ("[Musik] (Lachen)", True),
        ("...", True),
        ("Ah...", False),
        ("Hallo *Klingeln*", False),
        ("Kommt nicht hinterher.", False),
    ],
)
def test_is_non_speech(text, expected):
    assert listen.is_non_speech(text) is expected


def test_transcriber_coalesces_backlog_and_drops_noise_text():
    from datetime import UTC, datetime

    class Recorder(FakeBackend):
        def __init__(self):
            super().__init__()
            self.lengths = []

        def transcribe_pcm(self, pcm, language):
            self.lengths.append(len(pcm))
            return "*Klingeln*" if len(self.lengths) == 2 else "drei worte hier"

    backend = Recorder()
    transcriber = listen.Transcriber(backend, "de")
    now = datetime.now(UTC)
    for i in (1, 2, 3):
        transcriber.submit(listen.Utterance(i, b"\1\0" * 16000, i, i + 1, now, now))
    transcriber.stop()
    transcriber.run()  # im Test-Thread: alle drei liegen schon bereit
    assert len(backend.lengths) == 1
    gap = int(listen.RATE * listen.GAP_S) * 2
    assert backend.lengths[0] == 3 * 32000 + 2 * gap
    (record,) = transcriber.results
    assert record["merged"] == 3 and record["audio_s"] == 3.0
    assert record["text"] == "drei worte hier"

    transcriber = listen.Transcriber(backend, "de", coalesce=False)
    for i in (1, 2):
        transcriber.submit(listen.Utterance(i, b"\1\0" * 160, i, i + 1, now, now))
    transcriber.stop()
    transcriber.run()
    assert [r["merged"] for r in transcriber.results] == [1, 1]
    assert transcriber.non_speech == 1
    assert transcriber.results[0]["text"] == ""
