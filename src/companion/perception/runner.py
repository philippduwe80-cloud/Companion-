"""Bild-Dienst als eigenständiger Prozess (M1.4): ``python -m companion.perception``.

Läuft dort, wo MediaPipe installiert ist (Debian-proot, D7). Ergebnisse gehen
als JSON-Zeilen auf stdout, je Zeile ``{"name": …, "data": …}``; Meldungen
gehen auf stderr. Der Worker in Termux startet diesen Prozess und leitet die
Zeilen an den Server weiter (``companion.device.bridge``, docs/API.md §3c).

Mit ``--watch-stdin`` endet der Prozess, sobald stdin geschlossen wird. So
bleibt er nicht verwaist zurück, falls der Worker hart beendet wird.

Bilder bleiben im Speicher und werden nie gespeichert (CLAUDE.md §8).
"""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
from pathlib import Path
from typing import Any, TextIO

from companion.core.events import utc_now
from companion.core.sensor_schema import SensorState

from .pipeline import PipelineConfig, PosePipeline
from .sources import SourceError, open_frame_source

log = logging.getLogger("companion.perception")

EXIT_OK = 0
EXIT_SOURCE = 3
EXIT_SETUP = 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m companion.perception",
        description="Pose-Erkennung als Dienst; Ergebnisse als JSON-Zeilen.",
    )
    parser.add_argument(
        "--source",
        default="http://127.0.0.1:8080/video",
        help="Bildquelle (Stream-URL, Gerät, Video, Bild, synthetic)",
    )
    parser.add_argument("--model", required=True, help="Pose-Modell (.task)")
    parser.add_argument("--sensor", default="camera", help="Sensorname")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--num-poses", type=int, default=1)
    parser.add_argument(
        "--max-pose-rate",
        type=float,
        default=0.0,
        help="höchstens n vision.pose je Sekunde (0 = jedes Bild)",
    )
    parser.add_argument("--presence-interval", type=float, default=5.0)
    parser.add_argument("--stats-interval", type=float, default=60.0)
    parser.add_argument(
        "--watch-stdin", action="store_true", help="bei geschlossenem stdin enden"
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


class LineEmitter:
    """Schreibt Ereignisse als JSON-Zeilen; threadsicher."""

    def __init__(self, stream: TextIO):
        self.stream = stream
        self.lock = threading.Lock()
        self.broken = False

    def __call__(self, name: str, data: dict[str, Any]) -> None:
        line = json.dumps({"name": name, "data": data}, ensure_ascii=False)
        with self.lock:
            try:
                self.stream.write(line + "\n")
                self.stream.flush()
            except (BrokenPipeError, ValueError):
                # Leser weg (Worker beendet): nicht weiterarbeiten.
                self.broken = True
                raise


def emit_state(emit, sensor: str, recording: bool) -> None:
    state = SensorState(
        sensor=sensor,
        captured_at=utc_now(),
        sensor_type="camera",
        enabled=True,
        recording=recording,
    )
    emit(SensorState.EVENT_NAME, state.to_data())


def watch_stdin(stream: TextIO, on_eof) -> threading.Thread:
    def _watch():
        try:
            while stream.readline():
                pass
        except (OSError, ValueError):
            pass
        log.info("stdin geschlossen, Bild-Dienst endet.")
        on_eof()

    thread = threading.Thread(target=_watch, name="stdin-watch", daemon=True)
    thread.start()
    return thread


def run(
    args,
    stdout: TextIO,
    stdin: TextIO | None = None,
    detector=None,
    source=None,
) -> int:
    emit = LineEmitter(stdout)
    if source is None:
        source = open_frame_source(args.source, args.width)
    try:
        source.open()
    except SourceError as error:
        log.error("Bildquelle nicht verfügbar: %s", error)
        return EXIT_SOURCE
    if detector is None:
        from .pose import MediaPipePoseDetector

        try:
            detector = MediaPipePoseDetector(
                Path(args.model), args.num_poses, sensor=args.sensor
            )
        except RuntimeError as error:
            source.close()
            log.error("%s", error)
            return EXIT_SETUP

    pipeline = PosePipeline(
        source,
        detector,
        emit,
        args.sensor,
        PipelineConfig(
            max_pose_rate=args.max_pose_rate,
            presence_interval=args.presence_interval,
            stats_interval=args.stats_interval,
        ),
    )
    stopped = threading.Event()

    def stop(*_):
        stopped.set()
        pipeline.stop()

    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
    if stdin is not None:
        watch_stdin(stdin, stop)

    log.info(
        "Bild-Dienst: Quelle %s, Erkennung %s, Sensor %s",
        source.name,
        detector.name,
        args.sensor,
    )
    code = EXIT_OK
    try:
        emit_state(emit, args.sensor, recording=True)
        pipeline.run()
        if not stopped.is_set():
            code = EXIT_SOURCE
    except (BrokenPipeError, ValueError) as error:
        if not emit.broken:
            raise
        log.info("Ausgabe geschlossen (%s), Bild-Dienst endet.", error)
        return EXIT_OK
    finally:
        detector.close()
        source.close()
    if not emit.broken:
        try:
            emit_state(emit, args.sensor, recording=False)
        except (BrokenPipeError, ValueError):
            pass
    log.info(
        "Bild-Dienst beendet: %d Bilder, %d Posen", pipeline.frames, pipeline.poses_sent
    )
    return code


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        stream=sys.stderr,
        format="%(levelname)s %(name)s: %(message)s",
    )
    return run(args, sys.stdout, sys.stdin if args.watch_stdin else None)
