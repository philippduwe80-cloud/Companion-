"""Tests der Messskripte (M1.1) ohne Hardware und ohne schwere Pakete."""

import io
import json
import math
import struct
import sys
import wave
from types import SimpleNamespace

import pytest

from companion.bench import __main__ as cli
from companion.bench import common, mic, pose, stt


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def test_stats_percentiles():
    stats = common.Stats.of([4.0, 1.0, 3.0, 2.0, 5.0])
    assert (stats.count, stats.mean, stats.p50, stats.minimum, stats.maximum) == (
        5,
        3.0,
        3.0,
        1.0,
        5.0,
    )
    assert stats.p95 == pytest.approx(4.8)
    assert common.Stats.of([]) is None
    assert common.stats_dict([7.0])["p95"] == 7.0


def test_thermal_zones_parsed_and_filtered(tmp_path):
    for index, (kind, temp) in enumerate(
        [("cpu-big", "61500"), ("battery", "35"), ("broken", "x"), ("off", "-273000")]
    ):
        zone = tmp_path / f"thermal_zone{index}"
        zone.mkdir()
        (zone / "type").write_text(kind)
        (zone / "temp").write_text(temp)
    zones = common.read_thermal_zones(tmp_path)
    assert zones == {"thermal_zone0:cpu-big": 61.5, "thermal_zone1:battery": 35.0}
    summary = common.summarize_temperatures(zones)
    assert summary["max_c"] == 61.5
    assert common.read_thermal_zones(tmp_path / "missing") == {}
    assert common.summarize_temperatures({})["max_c"] is None


def test_thermal_log_respects_interval():
    clock = FakeClock()
    log = common.ThermalLog(interval=30, clock=clock, sampler=lambda: {"t": clock.now})
    log.maybe_sample()
    clock.advance(10)
    log.maybe_sample()
    clock.advance(25)
    log.maybe_sample()
    log.maybe_sample(force=True)
    assert [s["t"] for s in log.samples] == [0.0, 35.0, 35.0]


def test_write_result(tmp_path):
    path = common.write_result(tmp_path / "out", "info", {"value": 1})
    data = json.loads(path.read_text())
    assert data["benchmark"] == "info" and data["value"] == 1
    assert data["device"]["python"] == sys.version.split()[0]


def pcm(values):
    return struct.pack(f"<{len(values)}h", *values)


def test_levels():
    assert mic.levels(b"") == (mic.MIN_DBFS, mic.MIN_DBFS)
    assert mic.levels(pcm([0] * 100)) == (mic.MIN_DBFS, mic.MIN_DBFS)
    rms, peak = mic.levels(pcm([32767, -32768] * 50))
    assert rms == pytest.approx(0.0, abs=0.01) and peak == pytest.approx(0.0, abs=0.01)
    rms, peak = mic.levels(pcm([16384, -16384] * 50) + b"\x01")  # ungerades Byte
    assert rms == pytest.approx(-6.02, abs=0.01)


class TimedStream:
    """Liefert Blöcke und rückt die Uhr je Block vor (wie eine echte Quelle)."""

    def __init__(self, clock, chunks, step):
        self.clock, self.chunks, self.step = clock, list(chunks), step

    def read(self, size):
        if not self.chunks:
            return b""
        step = self.step.pop(0) if isinstance(self.step, list) else self.step
        self.clock.advance(step)
        return self.chunks.pop(0)


def test_measure_stream_counts_completeness_and_late_chunks():
    clock = FakeClock()
    block = pcm([1000] * 1600)  # 100 ms bei 16 kHz
    stream = TimedStream(clock, [block] * 10, [0.1] * 4 + [0.35] + [0.1] * 5)
    result = mic.measure_stream(stream, 16000, duration=60, chunk_ms=100, clock=clock)
    assert result["audio_s"] == 1.0
    assert result["late_chunks"] == 1
    assert result["first_chunk_ms"] == pytest.approx(100.0)
    assert result["completeness"] == pytest.approx(1.0 / 1.25, abs=0.01)
    assert result["rms_dbfs"]["p50"] == pytest.approx(
        20 * math.log10(1000 / 32768), abs=0.01
    )


def test_measure_stream_writes_wav(tmp_path):
    clock = FakeClock()
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        mic.measure_stream(
            TimedStream(clock, [pcm([5] * 1600)] * 3, 0.1),
            16000,
            duration=0.25,
            clock=clock,
            wav=wav,
        )
    with wave.open(str(path), "rb") as wav:
        assert wav.getnframes() == 1600 * 3


def test_mic_cli_with_custom_source(tmp_path):
    source = tmp_path / "source.py"
    source.write_text(
        "import sys, time\n"
        "for _ in range(100):\n"
        "    sys.stdout.buffer.write(b'\\x10\\x00' * 1600); sys.stdout.flush()\n"
        "    time.sleep(0.02)\n"
    )
    out = tmp_path / "out"
    code = cli.main(
        [
            "--out",
            str(out),
            "mic",
            "--duration",
            "0.5",
            "--command",
            f"{sys.executable} {source}",
        ]
    )
    assert code == 0
    result = json.loads(next(out.glob("mic-*.json")).read_text())
    assert result["audio_s"] > 0 and result["saved_wav"] is False


def test_mic_cli_reports_missing_source(tmp_path):
    code = cli.main(["--out", str(tmp_path), "mic", "--command", "/nicht/da"])
    assert code == 1
    assert not list(tmp_path.glob("*.json"))


def test_word_error_rate():
    assert stt.word_error_rate("Hallo Welt", "hallo, welt!") == 0.0
    assert stt.word_error_rate("der Hund läuft", "der Hund") == pytest.approx(1 / 3)
    assert stt.word_error_rate("a b", "a x b y") == 1.0
    assert stt.word_error_rate("", "") == 0.0


def make_wav(path, seconds=2.0, rate=16000):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * int(seconds * rate))
    return path


class FakeBackend:
    name = "fake"

    def __init__(self, clock):
        self.clock = clock
        self.loaded = False

    def load(self):
        self.clock.advance(3.0)
        self.loaded = True

    def transcribe(self, audio, language):
        assert self.loaded and language == "de"
        self.clock.advance(0.5)
        return "Hallo Welt"


def test_stt_measure_rtf_and_wer(tmp_path):
    clock = FakeClock()
    result = stt.measure(
        FakeBackend(clock),
        make_wav(tmp_path / "a.wav"),
        repeats=3,
        reference="Hallo schöne Welt",
        clock=clock,
    )
    assert result["load_s"] == 3.0
    assert result["rtf_p50"] == 0.25
    assert result["transcribe_s"]["count"] == 3
    assert result["wer"] == pytest.approx(0.333)


def test_whisper_cpp_backend_errors(tmp_path):
    backend = stt.WhisperCppBackend("/nicht/da", str(tmp_path / "m.bin"), 4)
    with pytest.raises(RuntimeError, match="Modelldatei fehlt"):
        backend.load()
    with pytest.raises(RuntimeError, match="nicht gefunden"):
        backend.transcribe(make_wav(tmp_path / "a.wav"), "de")


def test_whisper_cpp_backend_parses_output(tmp_path):
    fake_cli = tmp_path / "whisper-cli"
    fake_cli.write_text(f"#!{sys.executable}\nprint('  Hallo\\n Welt  ')\n")
    fake_cli.chmod(0o755)
    backend = stt.WhisperCppBackend(str(fake_cli), str(tmp_path / "m.bin"), 4)
    assert backend.transcribe(make_wav(tmp_path / "a.wav"), "de") == "Hallo Welt"


class FakeFrame:
    shape = (480, 640, 3)


class FakeDetector:
    name = "fake"

    def __init__(self, clock, with_person):
        self.clock, self.with_person, self.timestamps = clock, with_person, []

    def detect(self, rgb, timestamp_ms):
        self.timestamps.append(timestamp_ms)
        self.clock.advance(0.05)
        if not self.with_person(len(self.timestamps)):
            return []
        return [SimpleNamespace(to_data=lambda: {"landmarks": [0] * 33})]


def frames_with_delay(clock, count, delay=0.01):
    for _ in range(count):
        clock.advance(delay)
        yield FakeFrame()


def test_pose_measure_splits_capture_and_detection():
    clock = FakeClock()
    detector = FakeDetector(clock, with_person=lambda n: n % 2 == 0)
    result = pose.measure(
        detector, frames_with_delay(clock, 20), duration=100, warmup=4, clock=clock
    )
    assert result["frames"] == 20
    assert result["detect_ms"]["p50"] == pytest.approx(50.0)
    assert result["capture_ms"]["p50"] == pytest.approx(10.0)
    assert result["fps"] == pytest.approx(20 / 1.2, abs=0.01)
    assert result["person_ratio"] == 0.5
    assert result["frame_size"] == [640, 480]
    assert detector.timestamps == sorted(set(detector.timestamps))


def test_pose_measure_stops_after_duration():
    clock = FakeClock()
    detector = FakeDetector(clock, with_person=lambda n: False)
    result = pose.measure(
        detector, frames_with_delay(clock, 1000), duration=1.0, warmup=0, clock=clock
    )
    assert result["frames"] == 17  # 17 × 60 ms ≥ 1 s
    assert result["person_ratio"] == 0.0 and result["pose_payload_bytes"] is None


def test_point_clamps_visibility():
    from companion.perception.pose import _point

    point = _point(SimpleNamespace(x=0.1, y=0.2, z=-0.3, visibility=1.2))
    assert point == {"x": 0.1, "y": 0.2, "z": -0.3, "visibility": 1.0}
    assert _point(SimpleNamespace(x=0, y=0, z=0, visibility=None))["visibility"] == 0.0


def test_info_cli(tmp_path, capsys):
    assert cli.main(["--out", str(tmp_path), "info"]) == 0
    assert "Ergebnis:" in capsys.readouterr().out
    assert len(list(tmp_path.glob("info-*.json"))) == 1


def test_stream_reader_on_bytesio():
    result = mic.measure_stream(io.BytesIO(pcm([0] * 3200)), 16000, duration=5)
    assert result["audio_s"] == 0.2


def test_default_paths_do_not_depend_on_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = cli.build_parser().parse_args(["pose"])
    root = cli.project_root()
    assert (root / "pyproject.toml").is_file()
    assert args.out == str(root / "runtime/bench")
    assert args.model == str(root / "runtime/models/pose_landmarker_lite.task")


def real_pose(x=0.5, y=0.5, visibility=0.9):
    from companion.perception.schema import Pose

    points = [{"x": x, "y": y, "z": 0.0, "visibility": visibility}] * 33
    return Pose(
        sensor="bench/camera",
        captured_at="2026-12-10T10:00:00+00:00",
        person_index=0,
        image_width=640,
        image_height=480,
        landmarks=points,
    )


def test_recorder_writes_protocol_without_snapshots(tmp_path):
    from companion.bench.pose_protocol import PoseRecorder

    recorder = PoseRecorder(tmp_path, protocol=True, snapshot_every=0)
    recorder(1, FakeFrame(), [], 80.0, 0.1)
    recorder(2, FakeFrame(), [real_pose()], 75.5, 0.2)
    info = recorder.close()
    lines = [
        json.loads(line)
        for line in (tmp_path / info["directory"] / "protocol.jsonl")
        .read_text()
        .splitlines()
    ]
    assert [line["persons"] for line in lines] == [0, 1]
    person = lines[1]["poses"][0]
    assert person["visible_points"] == 33
    assert person["bbox"] == [0.5, 0.5, 0.5, 0.5]
    assert person["points"]["nose"] == [0.5, 0.5, 0.9]
    assert info["snapshots"] == 0


def test_recorder_protocol_follows_snapshot_interval(tmp_path):
    from companion.bench.pose_protocol import PoseRecorder

    recorder = PoseRecorder(tmp_path, protocol=True, snapshot_every=50)
    for index in range(1, 151):
        recorder(index, FakeFrame(), [], 70.0, index / 10)
    info = recorder.close()
    frames = [
        json.loads(line)["frame"]
        for line in (tmp_path / info["directory"] / "protocol.jsonl")
        .read_text()
        .splitlines()
    ]
    assert frames == [50, 100, 150]


def test_pose_summary_without_visible_points():
    from companion.bench.pose_protocol import pose_summary

    summary = pose_summary(real_pose(visibility=0.1))
    assert summary["visible_points"] == 0 and summary["bbox"] is None


def test_measure_calls_observer_for_every_frame():
    clock = FakeClock()
    seen = []
    pose.measure(
        FakeDetector(clock, with_person=lambda n: True),
        frames_with_delay(clock, 6),
        duration=100,
        warmup=0,
        clock=clock,
        observer=lambda i, rgb, poses, ms, t: seen.append((i, len(poses), ms)),
    )
    assert [i for i, _, _ in seen] == [1, 2, 3, 4, 5, 6]
    assert all(n == 1 and ms == pytest.approx(50.0) for _, n, ms in seen)


def test_recorder_draws_snapshots(tmp_path):
    cv2 = pytest.importorskip("cv2")
    numpy = pytest.importorskip("numpy")
    from companion.bench.pose_protocol import PoseRecorder

    recorder = PoseRecorder(tmp_path, protocol=False, snapshot_every=2, cv2=cv2)
    rgb = numpy.zeros((480, 640, 3), dtype=numpy.uint8)
    for index in range(1, 6):
        recorder(index, rgb, [real_pose(0.4, 0.6)], 70.0, index / 10)
    info = recorder.close()
    files = sorted(p.name for p in (tmp_path / info["directory"]).iterdir())
    assert files == ["frame_00002.jpg", "frame_00004.jpg"]
    image = cv2.imread(str(tmp_path / info["directory"] / "frame_00002.jpg"))
    assert image[288, 256].sum() > 0  # Punkt bei (0.4, 0.6) eingezeichnet
