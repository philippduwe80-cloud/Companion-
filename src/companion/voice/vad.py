"""Sprachaktivität: einfacher Energie-VAD mit gleitendem Grundrauschen.

Platzhalter bis zur Wahl eines Modell-VAD (Silero VAD braucht onnxruntime,
D7). Nur Standardbibliothek.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .levels import SAMPLE_WIDTH

RATE = 16000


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

    @property
    def active(self) -> bool:
        """Läuft gerade eine Äußerung?"""
        return self._active

    @property
    def start_s(self) -> float:
        """Beginn der laufenden Äußerung (Audiozeit, inkl. Vorlauf)."""
        return self._start_s

    def reset(self) -> None:
        """Verwirft eine laufende Äußerung (z. B. nach Neustart der Quelle)."""
        self._buffer = []
        self._preroll = []
        self._speech_run = 0
        self._silence_run = 0
        self._active = False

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
