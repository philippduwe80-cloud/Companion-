"""Kommandozeile der Messungen: ``python -m companion.bench <messung> …``."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from . import common

log = logging.getLogger("companion.bench")


def project_root() -> Path:
    """Projektordner (Checkout), damit Standardpfade vom aktuellen Ordner
    unabhängig sind. Ohne Checkout (installiertes Paket): aktueller Ordner."""
    root = Path(__file__).resolve().parents[3]
    return root if (root / "pyproject.toml").is_file() else Path.cwd()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m companion.bench",
        description="Messungen für M1.1 (Ergebnis als JSON unter --out).",
    )
    root = project_root()
    parser.add_argument(
        "--out", default=str(root / "runtime/bench"), help="Ergebnisordner"
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="benchmark", required=True)

    sub.add_parser("info", help="Gerät und Temperaturen anzeigen")

    thermal = sub.add_parser("thermal", help="Temperaturen über Zeit aufzeichnen")
    thermal.add_argument("--duration", type=float, default=1800.0)
    thermal.add_argument("--interval", type=float, default=30.0)

    mic = sub.add_parser("mic", help="Mikrofonstrom prüfen (Standardbibliothek)")
    mic.add_argument("--duration", type=float, default=60.0)
    mic.add_argument("--rate", type=int, default=16000)
    mic.add_argument("--chunk-ms", type=int, default=100)
    mic.add_argument("--command", help="eigene Quelle statt parec (s16le mono)")
    mic.add_argument("--save-wav", help="Aufnahme als WAV speichern (nur Test!)")

    stt = sub.add_parser("stt", help="Transkription messen")
    stt.add_argument("--audio", required=True, help="WAV, 16 kHz mono")
    stt.add_argument(
        "--backend", choices=["whisper.cpp", "faster-whisper"], required=True
    )
    stt.add_argument(
        "--model", required=True, help="ggml-Datei bzw. Modellname (base, small)"
    )
    stt.add_argument("--whisper-cli", default="whisper-cli")
    stt.add_argument("--compute-type", default="int8")
    stt.add_argument("--threads", type=int, default=0, help="0 = min(4, CPUs)")
    stt.add_argument("--language", default="de")
    stt.add_argument("--repeats", type=int, default=3)
    stt.add_argument("--reference", help="Textdatei mit dem gesprochenen Text")

    listen = sub.add_parser(
        "listen", help="Live: Mikrofon → Sprachabschnitte → Transkription"
    )
    listen.add_argument("--duration", type=float, default=300.0)
    listen.add_argument(
        "--backend",
        choices=["whisper-server", "whisper.cpp", "faster-whisper"],
        default="whisper-server",
    )
    listen.add_argument(
        "--model",
        default=str(Path.home() / "whisper.cpp/models/ggml-small-q8_0.bin"),
        help="ggml-Datei bzw. Modellname (faster-whisper)",
    )
    listen.add_argument(
        "--whisper-server",
        default=str(Path.home() / "whisper.cpp/build/bin/whisper-server"),
    )
    listen.add_argument(
        "--whisper-cli", default=str(Path.home() / "whisper.cpp/build/bin/whisper-cli")
    )
    listen.add_argument("--port", type=int, default=8178)
    listen.add_argument("--compute-type", default="int8")
    listen.add_argument("--threads", type=int, default=0, help="0 = min(4, CPUs)")
    listen.add_argument("--language", default="de")
    listen.add_argument("--chunk-ms", type=int, default=50)
    listen.add_argument(
        "--margin-db", type=float, default=12.0, help="VAD: dB über Grundrauschen"
    )
    listen.add_argument(
        "--full-ctx",
        action="store_true",
        help="immer 30-s-Fenster rechnen (langsamer, nur zum Vergleich)",
    )
    listen.add_argument(
        "--no-coalesce",
        action="store_true",
        help="Rückstau einzeln statt zusammengefasst abarbeiten (Vergleich)",
    )
    listen.add_argument(
        "--source",
        default="parec",
        help="Audioquelle: parec, parec:<gerät>, command:<befehl>, wav:<pfad>, "
        "silence, tone",
    )
    listen.add_argument("--command", help="Kurzform für --source command:<befehl>")
    listen.add_argument(
        "--reference", help="vorgelesener Text → Wortfehlerrate über alle Äußerungen"
    )
    listen.add_argument(
        "--protocol",
        action="store_true",
        help="erkannte Texte in <out>/listen-<zeit>/protocol.jsonl (nur Test!)",
    )

    pose = sub.add_parser("pose", help="Pose-Erkennung messen (MediaPipe)")
    pose.add_argument(
        "--source",
        default="synthetic",
        help="synthetic, Foto (.jpg/.png), Videodatei, Kamera-Nummer oder Stream-URL",
    )
    pose.add_argument(
        "--model", default=str(root / "runtime/models/pose_landmarker_lite.task")
    )
    pose.add_argument("--width", type=int, default=640)
    pose.add_argument("--duration", type=float, default=60.0)
    pose.add_argument("--num-poses", type=int, default=1)
    pose.add_argument(
        "--protocol",
        action="store_true",
        help="Protokoll in <out>/pose-<zeit>/protocol.jsonl "
        "(je Bild, mit --snapshot-every nur für diese Bilder)",
    )
    pose.add_argument(
        "--snapshot-every",
        type=int,
        default=0,
        metavar="N",
        help="jedes N-te Bild mit Skelett als JPEG speichern (nur Test!)",
    )
    return parser


def run_thermal(args) -> dict:
    samples = []
    deadline = time.monotonic() + args.duration
    while True:
        sample = common.sample_temperature()
        samples.append(sample)
        log.info("max %s °C, Akku %s °C", sample["max_c"], sample["battery_c"])
        if time.monotonic() + args.interval > deadline:
            break
        time.sleep(args.interval)
    return {"temperatures": samples}


def run_benchmark(args) -> dict:
    if args.benchmark == "info":
        return {"temperature": common.sample_temperature()}
    if args.benchmark == "thermal":
        return run_thermal(args)
    if args.benchmark == "mic":
        from . import mic

        return mic.run(args)
    if args.benchmark == "listen":
        from . import listen

        return listen.run(args)
    if args.benchmark == "stt":
        from . import stt

        return stt.run(args)
    from . import pose

    return pose.run(args)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    try:
        result = run_benchmark(args)
    except RuntimeError as error:
        log.error("%s", error)
        return 1
    except KeyboardInterrupt:
        log.error("Abgebrochen.")
        return 130

    path = common.write_result(Path(args.out), args.benchmark, result)
    summary = {
        k: v
        for k, v in result.items()
        if k not in ("temperatures", "text", "transcripts")
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"Ergebnis: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
