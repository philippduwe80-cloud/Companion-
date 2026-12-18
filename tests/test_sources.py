"""Tests der Quellen-Schnittstelle (M1.2) ohne Mikrofon, Kamera und OpenCV."""

from __future__ import annotations

import struct
import sys
import wave
from datetime import UTC, datetime, timedelta

import pytest

from companion.perception import sources as vision
from companion.voice import sources as audio

T0 = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def fixed_now():
    return T0


def pcm(samples):
    return struct.pack(f"<{len(samples)}h", *samples)


# --- Audio ------------------------------------------------------------------


def test_pcm_source_chunks_with_offsets_and_times():
    source = audio.PcmSource(pcm([1] * 4000), now=fixed_now)  # 250 ms
    with source:
        chunks = list(source.chunks(100))
    assert [len(c.pcm) for c in chunks] == [3200, 3200, 1600]
    assert [c.offset_s for c in chunks] == [0.0, 0.1, 0.2]
    assert chunks[1].captured_at == T0 + timedelta(seconds=0.1)
    assert chunks[2].duration_s == pytest.approx(0.05)
    assert not source.is_open


def test_read_requires_open():
    with pytest.raises(audio.SourceError, match="nicht geöffnet"):
        audio.PcmSource(b"").read()


def test_command_source_reads_stdout_and_ends():
    script = "import sys; sys.stdout.buffer.write(b'\\x01\\x00' * 2000)"
    source = audio.CommandAudioSource([sys.executable, "-c", script])
    with source:
        data = b"".join(c.pcm for c in source.chunks(50))
    assert data == b"\x01\x00" * 2000
    assert source.process.poll() is not None


def test_command_source_keeps_stderr_tail():
    script = "import sys; sys.stderr.write('kaputt\\n')"
    source = audio.CommandAudioSource([sys.executable, "-c", script])
    import time

    with source:
        assert source.read() is None
        source.process.wait()
        deadline = time.monotonic() + 5
        while "kaputt" not in source.stderr_tail() and time.monotonic() < deadline:
            time.sleep(0.05)
    assert "kaputt" in source.stderr_tail()


def test_command_source_missing_binary():
    with pytest.raises(audio.SourceError, match="nicht startbar"):
        audio.CommandAudioSource(["/nicht/da"]).open()


def test_command_source_can_be_closed_from_other_thread():
    import threading

    script = "import time; time.sleep(30)"
    source = audio.CommandAudioSource([sys.executable, "-c", script])
    source.open()
    timer = threading.Timer(0.3, source.close)
    timer.start()
    assert source.read(100) is None
    # Warten, bis close() samt Log-Ausgabe fertig ist; sonst schreibt der
    # Timer-Thread evtl. erst nach Testende ins geschlossene Log
    # ("--- Logging error ---", am Tower aufgetreten).
    timer.join(5)


def test_parec_command_and_hint():
    source = audio.ParecSource("OpenSL_ES_source", rate=16000)
    assert source.command[0] == "parec"
    assert "--device=OpenSL_ES_source" in source.command
    assert "--rate=16000" in source.command
    assert source.name == "parec:OpenSL_ES_source"


def write_wav(path, samples, rate=16000, channels=1):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm(samples))


def test_wav_source_realtime_and_loop(tmp_path):
    path = tmp_path / "a.wav"
    write_wav(path, [5] * 1600)  # 100 ms
    slept = []
    source = audio.WavFileSource(path, realtime=True, loop=True, sleep=slept.append)
    with source:
        chunks = [source.read(50) for _ in range(3)]
    assert all(len(c.pcm) == 1600 for c in chunks)
    assert slept == pytest.approx([0.05, 0.05, 0.05])
    assert chunks[2].offset_s == pytest.approx(0.1)


def test_wav_source_rejects_stereo_and_missing(tmp_path):
    path = tmp_path / "s.wav"
    write_wav(path, [0] * 200, channels=2)
    with pytest.raises(audio.SourceError, match="mono"):
        audio.WavFileSource(path)
    with pytest.raises(audio.SourceError, match="nicht lesbar"):
        audio.WavFileSource(tmp_path / "fehlt.wav")


def test_synthetic_source_pattern_and_duration():
    source = audio.SyntheticAudioSource([(0.1, 0), (0.1, 10000)], duration_s=0.25)
    with source:
        chunks = list(source.chunks(50))
    assert sum(len(c.pcm) for c in chunks) == int(0.25 * 16000) * 2
    silent = struct.unpack("<800h", chunks[0].pcm)
    loud = struct.unpack("<800h", chunks[2].pcm)
    assert max(map(abs, silent)) == 0
    assert max(map(abs, loud)) > 5000


@pytest.mark.parametrize(
    ("spec", "kind", "name"),
    [
        ("parec", audio.ParecSource, "parec"),
        ("parec:mic", audio.ParecSource, "parec:mic"),
        ("command:ffmpeg -i x -", audio.CommandAudioSource, "command:ffmpeg"),
        ("silence", audio.SyntheticAudioSource, "silence"),
        ("tone", audio.SyntheticAudioSource, "tone"),
    ],
)
def test_open_audio_source(spec, kind, name):
    source = audio.open_audio_source(spec)
    assert isinstance(source, kind)
    assert source.name == name


def test_open_audio_source_wav_and_unknown(tmp_path):
    path = tmp_path / "a.wav"
    write_wav(path, [0] * 160)
    assert isinstance(audio.open_audio_source(f"wav:{path}"), audio.WavFileSource)
    with pytest.raises(audio.SourceError, match="Unbekannte"):
        audio.open_audio_source("mikro")


# --- Bild -------------------------------------------------------------------


class Image:
    def __init__(self, label, width=4, height=3):
        self.label = label
        self.shape = (height, width, 3)


def test_replay_source_frames_and_loop():
    images = [Image("a"), Image("b")]
    with vision.ReplayFrameSource(images, now=fixed_now) as source:
        frames = list(source.frames())
    assert [f.rgb.label for f in frames] == ["a", "b"]
    assert [f.index for f in frames] == [1, 2]
    assert frames[0].size == (4, 3)
    assert frames[0].captured_at == T0

    with vision.ReplayFrameSource(images, loop=True) as source:
        labels = [source.read().rgb.label for _ in range(5)]
    assert labels == ["a", "b", "a", "b", "a"]


def test_frame_source_read_requires_open():
    with pytest.raises(vision.SourceError):
        vision.ReplayFrameSource([]).read()


class FakeCapture:
    """Liefert Bilder aus einer Liste; None = Lesefehler."""

    def __init__(self, script, opened=True):
        self.script = list(script)
        self.opened = opened
        self.released = False

    def isOpened(self):  # noqa: N802 - OpenCV-Name
        return self.opened

    def read(self):
        if not self.script:
            return False, None
        item = self.script.pop(0)
        return (item is not None), item

    def release(self):
        self.released = True


def make_opener(*captures):
    queue = list(captures)
    calls = []

    def opener(target):
        calls.append(target)
        return queue.pop(0)

    opener.calls = calls
    return opener


def test_capture_file_ends_without_reconnect():
    opener = make_opener(FakeCapture([Image("a")]))
    source = vision.CaptureFrameSource("video.mp4", opener=opener)
    assert source.reconnect is False
    with source:
        assert [f.rgb.label for f in source.frames()] == ["a"]


def test_capture_stream_reconnects_with_backoff():
    slept = []
    first = FakeCapture([Image("a"), None])
    opener = make_opener(
        first, FakeCapture([], opened=False), FakeCapture([Image("b")])
    )
    source = vision.CaptureFrameSource(
        "http://127.0.0.1:8080/video", opener=opener, sleep=slept.append
    )
    assert source.reconnect is True
    with source:
        assert source.read().rgb.label == "a"
        assert source.read().rgb.label == "b"
    assert slept == [1.0, 2.0]
    assert source.reconnects == 1
    assert first.released


def test_capture_stream_gives_up_after_max_retries():
    opener = make_opener(
        FakeCapture([None]), FakeCapture([], opened=False), FakeCapture([None])
    )
    source = vision.CaptureFrameSource(
        "http://x/video", opener=opener, sleep=lambda s: None, max_retries=2
    )
    with source, pytest.raises(vision.SourceError, match="2 Versuchen"):
        source.read()


def test_capture_open_failure_and_camera_index():
    opener = make_opener(FakeCapture([], opened=False))
    with pytest.raises(vision.SourceError, match="nicht zu öffnen"):
        vision.CaptureFrameSource("0", opener=opener).open()
    assert opener.calls == [0]


def test_open_frame_source_kinds():
    assert isinstance(
        vision.open_frame_source("synthetic"), vision.SyntheticFrameSource
    )
    assert isinstance(vision.open_frame_source("foto.JPG"), vision.ImageFrameSource)
    stream = vision.open_frame_source("http://127.0.0.1:8080/video")
    assert isinstance(stream, vision.CaptureFrameSource) and stream.reconnect


def test_synthetic_frame_source_with_numpy():
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    with vision.SyntheticFrameSource(32, 24) as source:
        frame = source.read()
    assert frame.size == (32, 24)
