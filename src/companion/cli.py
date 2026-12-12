"""Kommandozeile: ``companion [--config PFAD] {status,server,worker,run}``."""

from __future__ import annotations

import argparse
import asyncio
import errno
import logging
import platform
import sys

from companion import __version__
from companion.config import ConfigError, load_config
from companion.core.logging_setup import setup_logging

log = logging.getLogger("companion")


def _print_status(config) -> int:
    print("=" * 45)
    print("COMPANION - NODE STATUS")
    print("=" * 45)
    print(f"Version:       {__version__}")
    print(f"Node ID:       {config.node.id}")
    print(f"Device:        {config.node.device_model}")
    print(f"Role:          {config.node.role}")
    print(f"Architecture:  {platform.machine()}")
    print(f"Python:        {sys.version.split()[0]}")
    print(f"Operating OS:  {platform.system()} {platform.release()}")
    print(f"Project:       {config.base_dir}")
    print(f"Config:        {config.source}")
    print("=" * 45)

    missing = 0
    for folder in ("data", "logs", "runtime"):
        path = config.base_dir / folder
        ok = path.is_dir()
        missing += not ok
        print(f"{folder:12} {'OK' if ok else 'MISSING'}")
    return 1 if missing else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="companion", description=__doc__)
    parser.add_argument("--config", help="Pfad zur TOML-Konfiguration")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Knoten- und Umgebungsstatus anzeigen")
    server = sub.add_parser("server", help="Zentralen Knoten starten")
    server.add_argument(
        "--console", action="store_true", help="Interaktive Konsole aktivieren"
    )
    sub.add_parser("worker", help="Worker-Knoten starten")
    run = sub.add_parser("run", help="Rolle aus der Konfiguration starten")
    run.add_argument("--console", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as error:
        print(f"Konfigurationsfehler: {error}", file=sys.stderr)
        return 2

    if args.command == "status":
        return _print_status(config)

    role = config.node.role if args.command == "run" else args.command
    log_dir = config.resolve(config.logging.dir) if config.logging.to_file else None
    log_file = setup_logging(
        config.node.id,
        config.logging.level,
        log_dir,
        max_bytes=config.logging.max_bytes,
        backup_count=config.logging.backup_count,
        stdout=config.logging.stdout,
    )
    log.info(
        "Companion %s startet als %s (Konfig: %s, Log: %s)",
        __version__,
        role,
        config.source,
        log_file,
    )

    # Import erst hier, damit 'status' ohne asyncio-Setup auskommt.
    from companion.nodes import run_server, run_worker

    try:
        if role == "server":
            asyncio.run(run_server(config, console=getattr(args, "console", False)))
        else:
            asyncio.run(run_worker(config))
    except KeyboardInterrupt:
        pass
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            log.exception("Unerwarteter Fehler, Prozess endet.")
            return 1
        log.error(
            "Port %s ist schon belegt: läuft bereits ein Server (z. B. über "
            "Termux:Boot)? Erst anhalten: sh scripts/stop.sh",
            config.server.port,
        )
        return 1
    except Exception:
        log.exception("Unerwarteter Fehler, Prozess endet.")
        return 1

    log.info("Companion beendet.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
