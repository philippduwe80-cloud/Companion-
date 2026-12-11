"""Bildquellen (M1.2): einheitliche Schnittstelle für Kamera-Stream, Datei, Mock.

Alle Quellen liefern RGB-Bilder (numpy-Array H×W×3, uint8) als ``Frame`` mit
Aufnahmezeit und laufender Nummer. Bilder bleiben im Speicher; keine Quelle
speichert sie (CLAUDE.md §8).

Kurzbeschreibungen für ``open_frame_source``:

==========================  ================================================
``http://…/video``          MJPEG-Stream, z. B. App „IP Webcam“ (D8)
``rtsp://…``, Videodatei    alles, was OpenCV öffnen kann
``0``, ``1`` …              Kamera-Nummer (Linux/Tower, nicht unter Android)
``bild.jpg``                ein Foto, endlos wiederholt (Test)
``synthetic``               Rauschen ohne Person (Mock, Grundlast)
==========================  ================================================

Streams werden bei Abbruch mit Wartezeit (1–30 s) neu geöffnet, damit ein
Hänger der Kamera-App den Dienst nicht beendet.

OpenCV/numpy werden erst beim Öffnen geladen (Extra ``perception``, D7); das
Modul selbst ist ohne sie importierbar.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

log = logging.getLogger(__name__)

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png")
VENV_HINT = (
    "OpenCV/numpy fehlen. In Debian: . ~/.venvs/companion/bin/activate "
    "(fehlt sie ganz: scripts/proot/setup-sensors.sh)"
)


class SourceError(RuntimeError):
    """Quelle nicht zu öffnen oder dauerhaft gestört."""


@dataclass(frozen=True, slots=True)
class Frame:
    rgb: Any  # numpy.ndarray H×W×3 uint8
    captured_at: datetime
    index: int

    @property
    def size(self) -> tuple[int, int]:
        """(Breite, Höhe)."""
        return int(self.rgb.shape[1]), int(self.rgb.shape[0])


def import_cv():
    try:
        import cv2
        import numpy
    except ImportError as error:
        raise SourceError(VENV_HINT) from error
    return cv2, numpy


def resize_to_width(cv2, image, width: int | None):
    if width and image.shape[1] != width:
        height = round(image.shape[0] * width / image.shape[1])
        image = cv2.resize(image, (width, height))
    return image


class FrameSource:
    """Basisklasse. Unterklassen implementieren ``_open``, ``_read``, ``_close``.

    ``read`` liefert das nächste Bild oder ``None``, wenn die Quelle endet.
    """

    name = "frames"

    def __init__(self, now: Callable[[], datetime] | None = None):
        self._now = now or (lambda: datetime.now(UTC))
        self._index = 0
        self.is_open = False

    def open(self) -> None:
        if self.is_open:
            return
        self._open()
        self.is_open = True
        log.info("Bildquelle geöffnet: %s", self.name)

    def read(self) -> Frame | None:
        if not self.is_open:
            raise SourceError(f"Quelle nicht geöffnet: {self.name}")
        rgb = self._read()
        if rgb is None:
            return None
        self._index += 1
        return Frame(rgb=rgb, captured_at=self._now(), index=self._index)

    def frames(self) -> Iterator[Frame]:
        while (frame := self.read()) is not None:
            yield frame

    def close(self) -> None:
        if self.is_open:
            self.is_open = False
            self._close()
            log.info("Bildquelle geschlossen: %s", self.name)

    def __enter__(self) -> FrameSource:
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _open(self) -> None:
        pass

    def _read(self):
        raise NotImplementedError

    def _close(self) -> None:
        pass


class ReplayFrameSource(FrameSource):
    """Mock: liefert vorgegebene Bilder (beliebige Objekte), optional endlos."""

    def __init__(
        self, images: Iterable[Any], loop: bool = False, name: str = "replay", **kw
    ):
        super().__init__(**kw)
        self.images = list(images)
        self.loop = loop
        self.name = name
        self._position = 0

    def _read(self):
        if self._position >= len(self.images):
            if not self.loop or not self.images:
                return None
            self._position = 0
        image = self.images[self._position]
        self._position += 1
        return image


class SyntheticFrameSource(ReplayFrameSource):
    """Rauschbilder ohne Person (Grundlast der Personensuche)."""

    def __init__(self, width: int = 640, height: int = 480, seed: int = 1, **kw):
        super().__init__([], loop=True, name="synthetic", **kw)
        self.width = width
        self.height = height
        self.seed = seed

    def _open(self) -> None:
        _, numpy = import_cv()
        generator = numpy.random.default_rng(self.seed)
        self.images = [
            generator.integers(0, 255, (self.height, self.width, 3), dtype=numpy.uint8)
            for _ in range(8)
        ]


class ImageFrameSource(ReplayFrameSource):
    """Ein Foto, endlos wiederholt."""

    def __init__(self, path: str, width: int | None = None, **kw):
        super().__init__([], loop=True, name=f"image:{path}", **kw)
        self.path = path
        self.width = width

    def _open(self) -> None:
        cv2, _ = import_cv()
        image = cv2.imread(self.path)
        if image is None:
            raise SourceError(f"Bild nicht lesbar: {self.path}")
        self.images = [
            cv2.cvtColor(resize_to_width(cv2, image, self.width), cv2.COLOR_BGR2RGB)
        ]


class CaptureFrameSource(FrameSource):
    """OpenCV ``VideoCapture``: Stream-URL, Videodatei oder Kamera-Nummer.

    Bei einem Stream (``reconnect=True``) wird nach Abbruch mit wachsender
    Wartezeit neu verbunden, höchstens ``max_retries`` Mal hintereinander
    (``None`` = unbegrenzt). Dateien enden normal.
    """

    def __init__(
        self,
        target: str,
        width: int | None = None,
        reconnect: bool | None = None,
        max_retries: int | None = None,
        min_delay: float = 1.0,
        max_delay: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        opener: Callable[[Any], Any] | None = None,
        **kw,
    ):
        super().__init__(**kw)
        self.target = target
        self.width = width
        is_stream = "://" in target
        self.reconnect = is_stream if reconnect is None else reconnect
        self.max_retries = max_retries
        self.min_delay = min_delay
        self.max_delay = max_delay
        self._sleep = sleep
        self._opener = opener
        self.name = f"capture:{target}"
        self.reconnects = 0
        self._capture = None
        self._cv2 = None

    def _make_capture(self):
        target = int(self.target) if self.target.isdigit() else self.target
        if self._opener is not None:
            return self._opener(target)
        return self._cv2.VideoCapture(target)

    def _open(self) -> None:
        if self._opener is None:
            self._cv2, _ = import_cv()
        self._capture = self._make_capture()
        if not self._capture.isOpened():
            raise SourceError(f"Quelle nicht zu öffnen: {self.target}")

    def _convert(self, image):
        if self._cv2 is None:  # Test mit eigenem opener: unverändert
            return image
        return self._cv2.cvtColor(
            resize_to_width(self._cv2, image, self.width), self._cv2.COLOR_BGR2RGB
        )

    def _read(self):
        ok, image = self._capture.read()
        if ok:
            return self._convert(image)
        if not self.reconnect:
            log.info("Quelle zu Ende: %s", self.target)
            return None
        return self._reopen()

    def _reopen(self):
        attempt = 0
        delay = self.min_delay
        while self.max_retries is None or attempt < self.max_retries:
            attempt += 1
            log.warning(
                "Bildquelle unterbrochen, neuer Versuch %d in %.0f s: %s",
                attempt,
                delay,
                self.target,
            )
            self._capture.release()
            self._sleep(delay)
            self._capture = self._make_capture()
            if self._capture.isOpened():
                ok, image = self._capture.read()
                if ok:
                    self.reconnects += 1
                    log.info("Bildquelle wieder verbunden: %s", self.target)
                    return self._convert(image)
            delay = min(self.max_delay, delay * 2)
        raise SourceError(
            f"Bildquelle nach {attempt} Versuchen nicht erreichbar: {self.target}"
        )

    def _close(self) -> None:
        if self._capture is not None:
            self._capture.release()


def open_frame_source(spec: str, width: int | None = 640) -> FrameSource:
    """Erzeugt eine Quelle aus der Kurzbeschreibung (siehe Moduldoku)."""
    if spec == "synthetic":
        size = width or 640
        return SyntheticFrameSource(size, round(size * 3 / 4))
    if spec.lower().endswith(IMAGE_SUFFIXES):
        return ImageFrameSource(spec, width)
    return CaptureFrameSource(spec, width)
