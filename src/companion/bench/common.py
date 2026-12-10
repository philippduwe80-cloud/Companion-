"""Gemeinsame Hilfen der Messungen: Statistik, Temperatur, Ergebnisdatei."""

from __future__ import annotations

import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

THERMAL_ROOT = Path("/sys/class/thermal")

VENV_HINT = (
    "In Debian die Umgebung aktivieren: . ~/.venvs/companion/bin/activate "
    "(fehlt sie ganz: scripts/proot/setup-sensors.sh)"
)


@dataclass(frozen=True)
class Stats:
    """Kennzahlen einer Messreihe (z. B. Millisekunden je Bild)."""

    count: int
    mean: float
    p50: float
    p95: float
    minimum: float
    maximum: float

    @classmethod
    def of(cls, samples: list[float]) -> Stats | None:
        if not samples:
            return None
        ordered = sorted(samples)
        return cls(
            count=len(ordered),
            mean=sum(ordered) / len(ordered),
            p50=_percentile(ordered, 0.50),
            p95=_percentile(ordered, 0.95),
            minimum=ordered[0],
            maximum=ordered[-1],
        )

    def to_dict(self, digits: int = 2) -> dict[str, float | int]:
        return {
            "count": self.count,
            "mean": round(self.mean, digits),
            "p50": round(self.p50, digits),
            "p95": round(self.p95, digits),
            "min": round(self.minimum, digits),
            "max": round(self.maximum, digits),
        }


def _percentile(ordered: list[float], fraction: float) -> float:
    """Perzentil mit linearer Interpolation (``ordered`` aufsteigend)."""
    if len(ordered) == 1:
        return ordered[0]
    position = fraction * (len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def stats_dict(samples: list[float], digits: int = 2) -> dict[str, Any] | None:
    stats = Stats.of(samples)
    return stats.to_dict(digits) if stats else None


# --- Temperatur -------------------------------------------------------------


def read_thermal_zones(root: Path = THERMAL_ROOT) -> dict[str, float]:
    """Temperaturen in °C aus /sys/class/thermal (unter Android oft gesperrt)."""
    temperatures: dict[str, float] = {}
    if not root.is_dir():
        return temperatures
    for zone in sorted(root.glob("thermal_zone*")):
        try:
            kind = (zone / "type").read_text().strip() or zone.name
            raw = int((zone / "temp").read_text().strip())
        except (OSError, ValueError):
            continue
        # Linux liefert Milligrad; manche Treiber direkt Grad.
        celsius = raw / 1000 if abs(raw) > 200 else float(raw)
        if -40 <= celsius <= 150:
            temperatures[f"{zone.name}:{kind}"] = round(celsius, 1)
    return temperatures


def read_battery_temperature(timeout: float = 10.0) -> float | None:
    """Akkutemperatur über Termux:API (``termux-battery-status``), falls da."""
    if shutil.which("termux-battery-status") is None:
        return None
    try:
        output = subprocess.run(
            ["termux-battery-status"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
        ).stdout
        value = json.loads(output).get("temperature")
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        log.debug("termux-battery-status fehlgeschlagen: %s", error)
        return None
    return round(float(value), 1) if isinstance(value, int | float) else None


def summarize_temperatures(zones: dict[str, float]) -> dict[str, Any]:
    """Höchstwert und die heißesten Zonen (CPU-Zonen sind am wichtigsten)."""
    if not zones:
        return {"max_c": None, "hottest": {}}
    hottest = dict(sorted(zones.items(), key=lambda item: -item[1])[:5])
    return {"max_c": max(zones.values()), "hottest": hottest}


def sample_temperature() -> dict[str, Any]:
    zones = read_thermal_zones()
    sample = summarize_temperatures(zones)
    sample["battery_c"] = read_battery_temperature()
    sample["time"] = datetime.now(UTC).isoformat()
    return sample


class ThermalLog:
    """Sammelt höchstens alle ``interval`` Sekunden eine Temperaturprobe."""

    def __init__(self, interval: float = 30.0, clock=time.monotonic, sampler=None):
        self.interval = interval
        self.clock = clock
        self.sampler = sampler or sample_temperature
        self.samples: list[dict[str, Any]] = []
        self._last: float | None = None

    def maybe_sample(self, force: bool = False) -> None:
        now = self.clock()
        if force or self._last is None or now - self._last >= self.interval:
            self._last = now
            self.samples.append(self.sampler())


# --- Ergebnis ---------------------------------------------------------------


def device_info() -> dict[str, Any]:
    """Beschreibung des Geräts ohne persönliche Daten."""
    info: dict[str, Any] = {
        "machine": platform.machine(),
        "system": platform.system(),
        "release": platform.release(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
        "termux": "com.termux" in os.environ.get("PREFIX", ""),
        "proot": _in_proot(),
    }
    model = _android_property("ro.product.model")
    if model:
        info["device_model"] = model
    return info


def _in_proot() -> bool:
    try:
        status = Path("/proc/self/status").read_text()
    except OSError:
        return False
    for line in status.splitlines():
        if line.startswith("TracerPid:"):
            return line.split()[1] != "0"
    return False


def _android_property(name: str) -> str | None:
    if shutil.which("getprop") is None:
        return None
    try:
        result = subprocess.run(
            ["getprop", name], capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def write_result(out_dir: Path, name: str, result: dict[str, Any]) -> Path:
    """Schreibt ``<name>-<zeit>.json`` und gibt den Pfad zurück."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"{name}-{stamp}.json"
    document = {
        "benchmark": name,
        "created_at": datetime.now(UTC).isoformat(),
        "device": device_info(),
        **result,
    }
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    return path
