"""Tests des Audio-Dienstes (M1.3) mit Mock-Quellen und Fake-Transkription."""

from __future__ import annotations

import asyncio
import math
import struct
from dataclasses import replace

import pytest

from companion.config import ConfigError, VoiceConfig, build_config
from companion.core.bus import EventBus
from companion.core.sensor_schema import parse_sensor_event
from companion.voice import levels
from companion.voice.service import VoiceModule
from companion.voice.sources import PcmSource

CONFIG = VoiceConfig(enabled=True, level_interval=0.5, silence_recover_s=2.0)


def tone(ms, amplitude=8000):
    n = 16 * ms
    return struct.pack(f"<{n}h", *(int(amplitude * math.sin(i / 5)) for i in range(n)))


def noise(ms, amplitude=30):
    n = 16 * ms
    return struct.pack(
        f"<{n}h", *((amplitude if i % 2 else -amplitude) for i in range(n))
    )


class FakeBackend:
    name = "fake/whisper"

    def __init__(self, texts=None):
        self.texts = list(texts or [])
        self.loaded = self.closed = False
        self.calls = []

    def load(self):
        self.loaded = True

    def transcribe_pcm(self, pcm, language):
        self.calls.append(len(pcm))
        return self.texts.pop(0) if self.texts else "hallo welt"

    def close(self):
        self.closed = True


class RecoverableSource(PcmSource):
    """Liefert erst Nullen (stumm), nach recover() echten Ton."""

    def __init__(self, muted, healthy):
        super().__init__(muted, name="parec")
        self.healthy = healthy
        self.recovered = 0

    def recover(self):
        self.recovered += 1
        self.close()
        self.pcm = self.healthy
        self.open()


async def collect(module, bus):
    events = []
    queue = bus.subscribe("*", maxsize=1000)
    await module.start()
    await asyncio.gather(module.task, return_exceptions=True)
    await asyncio.sleep(0.05)  # Ereignisse aus den Threads zustellen
    while not queue.empty():
        events.append(queue.get_nowait())
    return events


def names(events):
    return [e.name for e in events]


def test_voice_module_publishes_levels_vad_and_transcript(run):
    audio = noise(1000) + tone(1500) + noise(1000)
    backend = FakeBackend()

    async def scenario():
        bus = EventBus()
        module = VoiceModule(
            bus,
            CONFIG,
            "nord2-01",
            source_factory=lambda s: PcmSource(audio),
            backend=backend,
        )
        return module, await collect(module, bus)

    module, events = run(scenario())
    seen = names(events)
    assert seen[0] == "sensor.state" and seen[-1] == "sensor.state"
    assert events[0].payload["recording"] is True
    assert events[-1].payload["recording"] is False
    assert seen.count("audio.level") == 7  # 3,5 s / 0,5 s
    vad = [e.payload for e in events if e.name == "audio.vad"]
    assert [v["active"] for v in vad] == [True, False]
    assert 1.5 <= vad[1]["duration_s"] <= 2.6
    (transcript,) = [e for e in events if e.name == "speech.transcript"]
    assert transcript.payload["text"] == "hallo welt"
    assert transcript.source == "nord2-01/microphone"
    # Alle Sensordaten passen zum Schema.
    for event in events:
        if event.name != "voice.recovered":
            parse_sensor_event(event.name, event.payload)
    assert backend.loaded and backend.closed
    assert module.transcripts == 1


def test_voice_module_drops_noise_texts(run):
    audio = noise(1000) + tone(1500) + noise(1000)
    backend = FakeBackend(["*Klingeln*"])

    async def scenario():
        bus = EventBus()
        module = VoiceModule(
            bus, CONFIG, "n", source_factory=lambda s: PcmSource(audio), backend=backend
        )
        return await collect(module, bus)

    events = run(scenario())
    assert "speech.transcript" not in names(events)
    assert backend.calls


def test_voice_module_recovers_muted_microphone(run):
    source = RecoverableSource(
        b"\0" * 32000 * 3, noise(1000) + tone(1500) + noise(1000)
    )

    async def scenario():
        bus = EventBus()
        module = VoiceModule(
            bus, CONFIG, "n", source_factory=lambda s: source, backend=FakeBackend()
        )
        return module, await collect(module, bus)

    module, events = run(scenario())
    assert source.recovered == 1 and module.recoveries == 1
    (recovered,) = [e for e in events if e.name == "voice.recovered"]
    assert recovered.payload["silent_s"] == pytest.approx(2.0)
    assert "speech.transcript" in names(events)


def test_voice_module_without_transcription(run):
    audio = noise(500) + tone(1500) + noise(1000)
    config = replace(CONFIG, transcribe=False)

    async def scenario():
        bus = EventBus()
        module = VoiceModule(
            bus, config, "n", source_factory=lambda s: PcmSource(audio)
        )
        return await collect(module, bus)

    events = run(scenario())
    assert "audio.vad" in names(events)
    assert "speech.transcript" not in names(events)


def test_voice_module_stops_on_request(run):
    from companion.voice.sources import SyntheticAudioSource

    async def scenario():
        bus = EventBus()
        queue = bus.subscribe("audio.level")
        module = VoiceModule(
            bus,
            CONFIG,
            "n",
            source_factory=lambda s: SyntheticAudioSource([(1.0, 30)], realtime=True),
            backend=FakeBackend(),
        )
        await module.start()
        await asyncio.wait_for(queue.get(), 5)
        await module.stop()
        return module

    module = run(scenario())
    assert module.task.done() and module.task.exception() is None


def test_voice_module_source_error_closes_backend(run):
    from companion.voice.sources import SourceError

    backend = FakeBackend()

    def broken(spec):
        raise SourceError("kein Mikro")

    async def scenario():
        module = VoiceModule(
            EventBus(), CONFIG, "n", source_factory=broken, backend=backend
        )
        await module.start()
        await asyncio.gather(module.task, return_exceptions=True)
        return module

    module = run(scenario())
    assert isinstance(module.task.exception(), SourceError)
    assert backend.closed


def test_digital_silence():
    assert levels.is_digital_silence(b"\0" * 100)
    assert not levels.is_digital_silence(noise(10))


def test_voice_config_parsing_and_validation():
    config = build_config({"voice": {"enabled": True, "source": "tone", "threads": 2}})
    assert config.voice.enabled and config.voice.source == "tone"
    with pytest.raises(ConfigError, match="chunk_ms"):
        build_config({"voice": {"chunk_ms": 33}})
    with pytest.raises(ConfigError, match="unbekannte"):
        build_config({"voice": {"mikro": "x"}})


def test_server_node_registers_voice_module_only_when_enabled(tmp_path):
    from companion.nodes import ServerNode

    off = ServerNode(build_config({}))
    assert "voice" not in off.core.status_snapshot()
    on = ServerNode(
        build_config(
            {"voice": {"enabled": True, "model": "models/x.bin"}}, base_dir=tmp_path
        )
    )
    (module,) = [m for m in on.core.modules if m.name == "voice"]
    assert module.config.model == str(tmp_path / "models/x.bin")
    assert not module.config.whisper_server.startswith("~")
