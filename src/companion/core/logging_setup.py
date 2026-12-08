"""Zentrale Logging-Einrichtung für alle Companion-Prozesse.

Module holen sich ihren Logger mit ``logging.getLogger(__name__)``; nur der
Einstiegspunkt (CLI) ruft ``setup_logging`` auf.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)-7s [%(node_id)s] %(name)s: %(message)s"


class _NodeIdFilter(logging.Filter):
    def __init__(self, node_id: str):
        super().__init__()
        self.node_id = node_id

    def filter(self, record: logging.LogRecord) -> bool:
        record.node_id = self.node_id
        return True


def setup_logging(
    node_id: str,
    level: str = "INFO",
    log_dir: Path | None = None,
    max_bytes: int = 1_000_000,
    backup_count: int = 5,
    stdout: bool = True,
) -> Path | None:
    """Richtet Konsolen- und/oder rotierendes Datei-Logging ein.

    ``stdout=False`` schaltet die Konsolenausgabe ab, etwa im Boot-Betrieb,
    wo stdout in ``logs/boot.log`` umgeleitet ist und sonst jede Zeile doppelt
    (und ohne Rotation) dort landen würde.

    Gibt den Pfad der Logdatei zurück oder ``None`` ohne Datei-Logging.
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    root.setLevel(level.upper())
    formatter = logging.Formatter(LOG_FORMAT)
    node_filter = _NodeIdFilter(node_id)

    if stdout:
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(formatter)
        console.addFilter(node_filter)
        root.addHandler(console)

    log_file = None
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / f"companion-{node_id}.log"
        file_handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler.addFilter(node_filter)
        root.addHandler(file_handler)

    return log_file
