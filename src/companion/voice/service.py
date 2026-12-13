"""Audio-Dienst (M1.3): Mikrofon → Pegel → Sprachaktivität → Transkript.

Läuft als ``CompanionModule`` im Server-Knoten (nord2-01, Termux) und
veröffentlicht auf dem Event-Bus (Schemata in docs/API.md §3):

- ``sensor.state``     Mikrofon an/aus, Aufnahme läuft (Aufnahme erkennbar, §8)

Mit dem Datenschutz-Schalter (M1.7, ``switch``) wird die Quelle geschlossen
und bei PulseAudio ``module-sles-source`` entladen, damit Android das
Mikrofon freigibt; whisper-server bleibt geladen.
- ``audio.level``      Pegel je ``level_interval`` Sekunden
- ``audio.vad``        Beginn und Ende einer Äußerung
- ``speech.transcript`` erkannter Text (whisper-server, D11)
- ``voice.recovered``  Quelle nach Verstummen neu geladen (Betriebsmeldung)

Aufnahme und Transkription laufen in eigenen Threads, damit der Event-Loop
nie blockiert. Rohaudio bleibt im Speicher und wird nach der Transkription
verworfen. Nur Standardbibliothek; whisper-server ist ein eigener Prozess.
"""

from __future__ import annotations

import asyncio
import math
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from companion.core.events import Event
from companion.core.module import CompanionModule
from companion.core.privacy import SensorSwitch
from companion.core.sensor_schema import SchemaError, SensorData, SensorState

from .levels import MIN_DBFS, SAMPLE_WIDTH, is_digital_silence, levels
from .schema import AudioLevel, Transcript, VoiceActivity
from .sources import AudioSource, open_audio_source
from .vad import EnergyVad
from .whisper import GAP_S, WhisperServerBackend, is_non_speech


@dataclass
class _Utterance:
    pcm: bytes
    started_at: datetime
    ended_at: datetime


class VoiceModule(CompanionModule):
    """Audio-Kette als einzeln start- und testbarer Dienst."""

    stop_timeout = 15.0

    def __init__(
        self,
        bus,
        config,
        node_id: str,
        source_factory: Callable[[str], AudioSource] = open_audio_source,
        backend=None,
        clock: Callable[[], float] = time.monotonic,
        switch: SensorSwitch | None = None,
    ):
        super().__init__("voice", bus)
        # Datenschutz-Schalter (M1.7); ohne Angabe immer an.
        self.switch = switch or SensorSwitch("microphone")
        self._released = False
        self.config = config
        self.sensor = f"{node_id}/microphone"
        self.source_factory = source_factory
        self.backend = backend
        self.clock = clock
        self.recoveries = 0
        self.transcripts = 0
        self.dropped = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._source: AudioSource | None = None
        self._stop = threading.Event()
        self._queue: queue.Queue[_Utterance | None] = queue.Queue(8)

    # -- Ablauf ----------------------------------------------------------------
    async def run(self):
        self._loop = asyncio.get_running_loop()
        if self.backend is None and self.config.transcribe:
            self.backend = WhisperServerBackend(
                self.config.whisper_server,
                self.config.model,
                self.config.threads,
                self.config.language,
                self.config.port,
            )
        if self.backend is not None:
            await asyncio.to_thread(self.backend.load)
        try:
            while not self.stop_event.is_set():
                if self.switch.enabled:
                    await self._record()
                    continue
                # Datenschutz-Schalter aus (M1.7): kein Mikrofon offen.
                if not self._released:
                    await asyncio.to_thread(self._release_idle)
                await self._emit_state(recording=False)
                self.log.info("Mikrofon ausgeschaltet, warte auf Einschalten")
                await self.switch.wait_for(True, self.stop_event)
        finally:
            if self.backend is not None:
                await asyncio.to_thread(self.backend.close)
            await self._emit_state(recording=False)

    def _release_idle(self) -> None:
        """Beim Start mit ausgeschaltetem Mikrofon die Quelle freigeben."""
        release = getattr(self.source_factory(self.config.source), "release", None)
        if release is not None:
            release()
        self._released = True

    async def _record(self) -> None:
        """Nimmt auf, bis der Schalter aus geht oder das Modul endet."""
        self._stop.clear()
        self._queue = queue.Queue(8)
        self._source = self.source_factory(self.config.source)
        if self._released and hasattr(self._source, "recover"):
            # Nach dem Ausschalten Mikrofon in PulseAudio wieder laden.
            await asyncio.to_thread(self._source.recover)
        else:
            await asyncio.to_thread(self._source.open)
        self._released = False
        await self._emit_state(recording=True)
        transcriber = threading.Thread(
            target=self._transcribe_loop, name="voice-stt", daemon=True
        )
        transcriber.start()
        capture = asyncio.create_task(asyncio.to_thread(self._capture_loop))
        stopper = asyncio.create_task(self.stop_event.wait())
        switched_off = asyncio.create_task(self.switch.wait_for(False))
        try:
            done, _ = await asyncio.wait(
                {capture, stopper, switched_off}, return_when=asyncio.FIRST_COMPLETED
            )
            if capture in done:
                capture.result()  # Fehler der Aufnahme → Neustart durch den Core
                if not self.stop_event.is_set() and self.switch.enabled:
                    raise RuntimeError(f"Audioquelle beendet: {self._source.name}")
        finally:
            self._stop.set()
            self._source.close()  # beendet ein blockierendes read()
            stopper.cancel()
            switched_off.cancel()
            await asyncio.gather(capture, stopper, switched_off, return_exceptions=True)
            self._queue.put(None)
            await asyncio.to_thread(transcriber.join, 10)
            if not self.switch.enabled:
                release = getattr(self._source, "release", None)
                if release is not None:
                    await asyncio.to_thread(release)
                    self._released = True
                self.log.warning("Mikrofon per Datenschutz-Schalter ausgeschaltet")

    # -- Aufnahme (Thread) -------------------------------------------------------
    def _capture_loop(self) -> None:
        config = self.config
        vad = EnergyVad(
            chunk_ms=config.chunk_ms,
            margin_db=config.margin_db,
            max_utterance_s=config.max_utterance_s,
        )
        window: list[tuple[float, float]] = []  # (rms, peak) je Block
        window_start: datetime | None = None
        silent_s = 0.0
        base: datetime | None = None
        while not self._stop.is_set():
            chunk = self._source.read(config.chunk_ms)
            if chunk is None:
                return
            if base is None or chunk.offset_s == 0.0:
                base = chunk.captured_at - timedelta(seconds=chunk.offset_s)

            silent_s = (
                silent_s + chunk.duration_s if is_digital_silence(chunk.pcm) else 0
            )
            if config.silence_recover_s and silent_s >= config.silence_recover_s:
                self._recover(silent_s)
                vad.reset()
                silent_s, base, window, window_start = 0.0, None, [], None
                continue

            rms, peak = levels(chunk.pcm)
            window_start = window_start or chunk.captured_at
            window.append((rms, peak))
            if len(window) * config.chunk_ms >= config.level_interval * 1000:
                self._emit_level(window_start, window)
                window, window_start = [], None

            was_active = vad.active
            end_s = chunk.offset_s + chunk.duration_s
            cut = vad.feed(chunk.pcm, rms, end_s)
            if vad.active and not was_active:
                self._emit(
                    VoiceActivity,
                    captured_at=_iso(base + timedelta(seconds=vad.start_s)),
                    active=True,
                )
            if cut is not None:
                pcm, start_s, stop_s, _ = cut
                ended = base + timedelta(seconds=stop_s)
                self._emit(
                    VoiceActivity,
                    captured_at=_iso(ended),
                    active=False,
                    duration_s=round(stop_s - start_s, 3),
                )
                self._submit(_Utterance(pcm, base + timedelta(seconds=start_s), ended))

    def _recover(self, silent_s: float) -> None:
        self.recoveries += 1
        self.log.warning(
            "Mikrofon liefert seit %.0f s nur Nullen (Android-Stummschaltung?), "
            "lade Quelle neu (%d. Mal)",
            silent_s,
            self.recoveries,
        )
        recover = getattr(self._source, "recover", None)
        if recover is not None:
            recover()
        else:
            self._source.close()
            self._source.open()
        self._publish(
            Event(
                source=self.sensor,
                name="voice.recovered",
                payload={"silent_s": round(silent_s, 1), "count": self.recoveries},
            )
        )

    def _submit(self, utterance: _Utterance) -> None:
        if self.backend is None:
            return
        try:
            self._queue.put_nowait(utterance)
        except queue.Full:
            self.dropped += 1
            self.log.warning("Transkription kommt nicht hinterher: Äußerung verworfen")

    # -- Transkription (Thread) --------------------------------------------------
    def _transcribe_loop(self) -> None:
        finished = False
        while not finished:
            item = self._queue.get()
            if item is None:
                return
            batch = [item]
            # Rückstau in einer Anfrage erledigen (feste Grundzeit je Anfrage).
            while True:
                try:
                    more = self._queue.get_nowait()
                except queue.Empty:
                    break
                if more is None:
                    finished = True
                    break
                batch.append(more)
            self._transcribe(batch)

    def _transcribe(self, batch: list[_Utterance]) -> None:
        gap = b"\0" * int(16000 * GAP_S) * SAMPLE_WIDTH
        pcm = gap.join(u.pcm for u in batch)
        for utterance in batch:
            utterance.pcm = b""  # Rohaudio sofort verwerfen
        started = self.clock()
        try:
            text = self.backend.transcribe_pcm(pcm, self.config.language)
        except RuntimeError as error:
            self.log.error("Transkription fehlgeschlagen: %s", error)
            return
        finally:
            pcm = b""
        if is_non_speech(text):
            return
        self.transcripts += 1
        self._emit(
            Transcript,
            captured_at=_iso(batch[0].started_at),
            text=text,
            language=self.config.language,
            ended_at=_iso(batch[-1].ended_at),
            model=self.backend.name,
            processing_s=round(self.clock() - started, 3),
        )

    # -- Ereignisse ---------------------------------------------------------------
    def _emit_level(self, start: datetime, window: list[tuple[float, float]]) -> None:
        energy = sum(10 ** (rms / 10) for rms, _ in window) / len(window)
        rms = max(MIN_DBFS, 10 * math.log10(energy)) if energy > 0 else MIN_DBFS
        peak = max(peak for _, peak in window)
        self._emit(
            AudioLevel,
            captured_at=_iso(start),
            rms_dbfs=round(min(rms, peak), 1),
            peak_dbfs=round(peak, 1),
            window_ms=float(len(window) * self.config.chunk_ms),
        )

    async def _emit_state(self, recording: bool) -> None:
        state = SensorState.now(
            sensor=self.sensor,
            sensor_type="microphone",
            enabled=self.switch.enabled,
            recording=recording,
        )
        await self.bus.publish(self._event(state))

    def _event(self, data: SensorData) -> Event:
        name = type(data).EVENT_NAME
        return Event(source=self.sensor, name=name, payload=data.to_data())

    def _emit(self, cls: type[SensorData], **fields) -> None:
        """Aus einem Thread: Sensordaten bauen (prüft das Schema), auf den Bus."""
        try:
            data = cls(sensor=self.sensor, **fields)
        except SchemaError as error:
            self.log.warning("%s verworfen, passt nicht zum Schema: %s", cls, error)
            return
        self._publish(self._event(data))

    def _publish(self, event: Event) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(self.bus.publish(event), self._loop)


def _iso(moment: datetime) -> str:
    return moment.isoformat()
