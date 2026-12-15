"""Laden und Prüfen der Knotenkonfiguration (TOML + Umgebungsvariablen).

Reihenfolge der Quellen (spätere überschreiben frühere):
1. Standardwerte in den Dataclasses
2. TOML-Datei (``--config``, ``COMPANION_CONFIG`` oder ``config/local.toml``)
3. Umgebungsvariablen (siehe ``ENV_OVERRIDES``)

Relative Pfade werden gegen den Projektordner aufgelöst: den Ordner über der
Konfigurationsdatei (``<projekt>/config/x.toml``) oder ``COMPANION_HOME``.

Zugangsdaten gehören nicht in die Konfigurationsdateien im Repository.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "local.toml"

VALID_ROLES = ("server", "worker")
CAMERA_ROLES = ("main", "sub")
CAMERA_KINDS = ("rgb", "rgbd")
# Kennung der Kamera, wenn [[cameras]] fehlt (Stand M1a, Sensor <knoten>/camera).
DEFAULT_CAMERA_ID = "camera"
VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class ConfigError(ValueError):
    """Konfiguration fehlt oder ist ungültig."""


@dataclass(frozen=True)
class NodeConfig:
    id: str = "companion-node"
    device_model: str = "unknown"
    role: str = "server"


@dataclass(frozen=True)
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8765
    heartbeat_timeout: float = 15.0
    # Größter erlaubter Uhrzeitversatz eines Workers in Sekunden (M1b.1);
    # darüber warnt der Server und meldet clock.offset.
    max_clock_offset: float = 0.1


@dataclass(frozen=True)
class WorkerConfig:
    server_host: str = "127.0.0.1"
    server_port: int = 8765
    heartbeat_interval: float = 5.0
    connect_timeout: float = 10.0
    reconnect_min_delay: float = 1.0
    reconnect_max_delay: float = 30.0
    capabilities: tuple[str, ...] = ("worker_agent",)


@dataclass(frozen=True)
class LoggingConfig:
    level: str = "INFO"
    dir: str = "logs"
    to_file: bool = True
    # Konsolenausgabe; im Boot-Betrieb aus (COMPANION_LOG_STDOUT=false).
    stdout: bool = True
    # Rotation der Logdatei: Größe je Datei in Bytes und Anzahl alter Dateien.
    max_bytes: int = 1_000_000
    backup_count: int = 5


@dataclass(frozen=True)
class VoiceConfig:
    """Audio-Dienst (M1.3): Mikrofon → Sprachaktivität → Transkript."""

    enabled: bool = False
    # Quelle, siehe companion.voice.sources: parec, parec:<gerät>, command:…, tone
    source: str = "parec"
    # Transkription mit whisper-server (D11); aus = nur Pegel und VAD.
    transcribe: bool = True
    whisper_server: str = "~/whisper.cpp/build/bin/whisper-server"
    model: str = "~/whisper.cpp/models/ggml-small-q8_0.bin"
    threads: int = 4
    port: int = 8178
    language: str = "de"
    chunk_ms: int = 50
    # VAD: Abstand über dem Grundrauschen in dB (kleiner = empfindlicher).
    margin_db: float = 12.0
    max_utterance_s: float = 20.0
    # Pegelmeldung audio.level alle n Sekunden.
    level_interval: float = 1.0
    # Nur Nullen so lange → Quelle neu laden (Android-Stummschaltung); 0 = aus.
    silence_recover_s: float = 5.0


@dataclass(frozen=True)
class VisionConfig:
    """Bild-Dienst (M1.4): Kamera → Pose, als Teilprozess des Workers."""

    enabled: bool = False
    # Vorsatz für den Start in Debian-proot (leer = direkt im selben System).
    launcher: str = "proot-distro login debian --"
    # Python mit MediaPipe, aus Sicht des Launchers (~ = Home in Debian).
    python: str = "~/.venvs/companion/bin/python"
    # Bildquelle, siehe companion.perception.sources (IP Webcam lokal, D7).
    source: str = "http://127.0.0.1:8080/video"
    model: str = "runtime/models/pose_landmarker_lite.task"
    width: int = 640
    num_poses: int = 1
    # Höchstens n vision.pose je Sekunde an den Server; 0 = jedes Bild.
    max_pose_rate: float = 0.0
    # vision.person spätestens alle n Sekunden (Lebenszeichen).
    presence_interval: float = 5.0
    # Neustart nach Prozessende mit wachsender Wartezeit.
    restart_min_delay: float = 2.0
    restart_max_delay: float = 60.0


@dataclass(frozen=True)
class DashboardConfig:
    """Dashboard (M1.6, D10/D14): FastAPI in Debian-proot, gestartet vom Server."""

    enabled: bool = False
    # Adresse im WLAN; 127.0.0.1 = nur auf dem Gerät selbst.
    host: str = "0.0.0.0"
    port: int = 8000
    # Zugangstoken (leer = ohne). Besser per COMPANION_DASHBOARD_TOKEN setzen.
    token: str = ""
    # Vorsatz und Python wie beim Bild-Dienst ([vision]).
    launcher: str = "proot-distro login debian --"
    python: str = "~/.venvs/companion/bin/python"
    # Anzahl gezeigter Transkripte.
    transcripts: int = 20
    # Knoten- und Modulstatus alle n Sekunden an das Dashboard.
    snapshot_interval: float = 2.0
    restart_min_delay: float = 2.0
    restart_max_delay: float = 60.0


@dataclass(frozen=True)
class CameraConfig:
    """Eine Kamera dieses Geräts (M1b.1, Abschnitt ``[[cameras]]``).

    Lage im Raum: ``position`` in Metern in Raumkoordinaten (x, y waagerecht,
    z nach oben), ``orientation`` in Grad als Gieren, Nicken, Rollen der
    Blickrichtung (Gieren um z, Nicken positiv = nach unten geneigt, Rollen um
    die Blickrichtung). ``pose_since`` ist der Zeitpunkt, ab dem diese Lage
    gilt (ISO 8601); leer = schon immer. Ohne ``position`` ist die Lage
    unbekannt und Positionen bleiben in Kamerakoordinaten.
    """

    id: str = DEFAULT_CAMERA_ID
    role: str = "main"
    kind: str = "rgb"
    # Bildwinkel horizontal/vertikal in Grad (0 = unbekannt).
    fov_h_deg: float = 0.0
    fov_v_deg: float = 0.0
    position: tuple[float, ...] = ()
    orientation: tuple[float, ...] = (0.0, 0.0, 0.0)
    pose_since: str = ""
    # Bildquelle dieser Kamera; leer = [vision] source.
    source: str = ""

    @property
    def has_pose(self) -> bool:
        return len(self.position) == 3


@dataclass(frozen=True)
class CompanionConfig:
    node: NodeConfig = field(default_factory=NodeConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    worker: WorkerConfig = field(default_factory=WorkerConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    vision: VisionConfig = field(default_factory=VisionConfig)
    dashboard: DashboardConfig = field(default_factory=DashboardConfig)
    cameras: tuple[CameraConfig, ...] = ()
    base_dir: Path = PROJECT_ROOT
    source: Path | None = None

    def resolve(self, relative: str) -> Path:
        """Löst einen Pfad aus der Konfiguration relativ zum Projektordner auf."""
        path = Path(relative)
        return path if path.is_absolute() else self.base_dir / path

    def vision_cameras(self) -> tuple[CameraConfig, ...]:
        """Kameras für den Bild-Dienst: ``[[cameras]]`` oder die eine
        Standardkamera (wie M1a)."""
        return self.cameras or (CameraConfig(),)


# Umgebungsvariable -> (Abschnitt, Schlüssel)
ENV_OVERRIDES: dict[str, tuple[str, str]] = {
    "COMPANION_NODE_ID": ("node", "id"),
    "COMPANION_ROLE": ("node", "role"),
    "COMPANION_SERVER_BIND": ("server", "host"),
    "COMPANION_SERVER_PORT": ("server", "port"),
    "COMPANION_SERVER_HOST": ("worker", "server_host"),
    "COMPANION_LOG_LEVEL": ("logging", "level"),
    "COMPANION_LOG_STDOUT": ("logging", "stdout"),
    "COMPANION_DASHBOARD_TOKEN": ("dashboard", "token"),
}

_SECTIONS = {
    "node": NodeConfig,
    "server": ServerConfig,
    "worker": WorkerConfig,
    "logging": LoggingConfig,
    "voice": VoiceConfig,
    "vision": VisionConfig,
    "dashboard": DashboardConfig,
}


def _coerce(section: str, key: str, value: Any, target: Any) -> Any:
    """Wandelt einen Rohwert in den Typ des Standardwerts um."""
    where = f"[{section}] {key}"

    if isinstance(target, bool):
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in (
            "1",
            "true",
            "yes",
            "0",
            "false",
            "no",
        ):
            return value.lower() in ("1", "true", "yes")
        raise ConfigError(f"{where}: Wahrheitswert erwartet, erhalten {value!r}")

    if isinstance(target, int):
        try:
            if isinstance(value, bool):
                raise TypeError
            return int(value)
        except (TypeError, ValueError) as error:
            raise ConfigError(
                f"{where}: Ganzzahl erwartet, erhalten {value!r}"
            ) from error

    if isinstance(target, float):
        try:
            if isinstance(value, bool):
                raise TypeError
            return float(value)
        except (TypeError, ValueError) as error:
            raise ConfigError(f"{where}: Zahl erwartet, erhalten {value!r}") from error

    if isinstance(target, tuple) and (not target or isinstance(target[0], float)):
        if not isinstance(value, list | tuple) or not all(
            isinstance(item, int | float) and not isinstance(item, bool)
            for item in value
        ):
            raise ConfigError(f"{where}: Liste von Zahlen erwartet")
        return tuple(float(item) for item in value)

    if isinstance(target, tuple):
        if isinstance(value, str):
            value = [item.strip() for item in value.split(",")]
        if not isinstance(value, list | tuple) or not all(
            isinstance(item, str) for item in value
        ):
            raise ConfigError(f"{where}: Liste von Texten erwartet")
        return tuple(item for item in value if item)

    if not isinstance(value, str):
        raise ConfigError(f"{where}: Text erwartet, erhalten {value!r}")
    return value


def _build_section(name: str, raw: dict[str, Any], cls: type | None = None) -> Any:
    cls = cls or _SECTIONS[name]
    defaults = cls()
    known = {f.name for f in fields(cls)}

    unknown = set(raw) - known
    if unknown:
        raise ConfigError(f"[{name}]: unbekannte Schlüssel {sorted(unknown)}")

    values = {
        key: _coerce(name, key, value, getattr(defaults, key))
        for key, value in raw.items()
    }
    return replace(defaults, **values)


def _build_cameras(raw: Any) -> tuple[CameraConfig, ...]:
    if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
        raise ConfigError("[[cameras]] muss eine Liste von Tabellen sein")
    return tuple(_build_section("cameras", item, CameraConfig) for item in raw)


def _validate_cameras(cameras: tuple[CameraConfig, ...], max_offset: float) -> None:
    if max_offset <= 0:
        raise ConfigError("[server] max_clock_offset muss > 0 sein")
    ids = [camera.id for camera in cameras]
    if len(set(ids)) != len(ids):
        raise ConfigError(f"[[cameras]] Kennungen doppelt: {ids}")
    if sum(camera.role == "main" for camera in cameras) > 1:
        raise ConfigError("[[cameras]] höchstens eine Kamera mit role = main")
    for camera in cameras:
        where = f"[[cameras]] {camera.id!r}"
        if not camera.id.strip() or "/" in camera.id or " " in camera.id:
            raise ConfigError(f"{where}: id ohne Leer- und Schrägstriche nötig")
        if camera.role not in CAMERA_ROLES:
            raise ConfigError(f"{where}: role muss eine von {CAMERA_ROLES} sein")
        if camera.kind not in CAMERA_KINDS:
            raise ConfigError(f"{where}: kind muss eine von {CAMERA_KINDS} sein")
        for fov in (camera.fov_h_deg, camera.fov_v_deg):
            if not 0 <= fov < 180:
                raise ConfigError(f"{where}: Bildwinkel 0 bis < 180° erwartet")
        if len(camera.position) not in (0, 3):
            raise ConfigError(f"{where}: position braucht [x, y, z] in Metern")
        if len(camera.orientation) != 3:
            raise ConfigError(
                f"{where}: orientation braucht [gieren, nicken, rollen] in Grad"
            )
        if camera.pose_since:
            try:
                since = datetime.fromisoformat(camera.pose_since)
            except ValueError as error:
                raise ConfigError(f"{where}: pose_since kein ISO-8601") from error
            if since.tzinfo is None:
                raise ConfigError(f"{where}: pose_since braucht eine Zeitzone")


def _validate(config: CompanionConfig) -> None:
    if not config.node.id.strip():
        raise ConfigError("[node] id darf nicht leer sein")
    if config.node.role not in VALID_ROLES:
        raise ConfigError(
            f"[node] role muss eine von {VALID_ROLES} sein, "
            f"erhalten {config.node.role!r}"
        )
    for port in (config.server.port, config.worker.server_port):
        if not 0 <= port <= 65535:
            raise ConfigError(f"Ungültiger Port: {port}")
    if config.server.heartbeat_timeout <= 0:
        raise ConfigError("[server] heartbeat_timeout muss > 0 sein")
    worker = config.worker
    if worker.heartbeat_interval <= 0 or worker.connect_timeout <= 0:
        raise ConfigError("[worker] Intervalle müssen > 0 sein")
    if not 0 < worker.reconnect_min_delay <= worker.reconnect_max_delay:
        raise ConfigError(
            "[worker] 0 < reconnect_min_delay <= reconnect_max_delay verletzt"
        )
    if config.logging.level.upper() not in VALID_LOG_LEVELS:
        raise ConfigError(f"[logging] level ungültig: {config.logging.level!r}")
    if config.logging.max_bytes <= 0:
        raise ConfigError("[logging] max_bytes muss > 0 sein")
    if config.logging.backup_count < 1:
        # backupCount=0 hieße: keine Rotation, die Datei wächst unbegrenzt.
        raise ConfigError("[logging] backup_count muss >= 1 sein")
    voice = config.voice
    if voice.chunk_ms not in (10, 20, 25, 50, 100):
        raise ConfigError("[voice] chunk_ms muss 10, 20, 25, 50 oder 100 sein")
    if voice.threads < 1 or not 0 < voice.port <= 65535:
        raise ConfigError("[voice] threads >= 1 und gültiger port erwartet")
    if voice.level_interval <= 0 or voice.max_utterance_s <= 0:
        raise ConfigError("[voice] level_interval und max_utterance_s müssen > 0 sein")
    if voice.silence_recover_s < 0:
        raise ConfigError("[voice] silence_recover_s muss >= 0 sein")
    vision = config.vision
    if vision.width < 64 or not 1 <= vision.num_poses <= 5:
        raise ConfigError("[vision] width >= 64 und num_poses 1–5 erwartet")
    if vision.max_pose_rate < 0 or vision.presence_interval <= 0:
        raise ConfigError(
            "[vision] max_pose_rate >= 0 und presence_interval > 0 erwartet"
        )
    if not 0 < vision.restart_min_delay <= vision.restart_max_delay:
        raise ConfigError(
            "[vision] 0 < restart_min_delay <= restart_max_delay verletzt"
        )
    if vision.enabled and not (vision.python.strip() and vision.source.strip()):
        raise ConfigError("[vision] python und source dürfen nicht leer sein")
    dashboard = config.dashboard
    if not 0 < dashboard.port <= 65535 or not dashboard.host.strip():
        raise ConfigError("[dashboard] host und gültiger port erwartet")
    if dashboard.transcripts < 1 or dashboard.snapshot_interval <= 0:
        raise ConfigError("[dashboard] transcripts >= 1, snapshot_interval > 0")
    if not 0 < dashboard.restart_min_delay <= dashboard.restart_max_delay:
        raise ConfigError(
            "[dashboard] 0 < restart_min_delay <= restart_max_delay verletzt"
        )
    if dashboard.enabled and not dashboard.python.strip():
        raise ConfigError("[dashboard] python darf nicht leer sein")
    if not (config.logging.to_file or config.logging.stdout):
        raise ConfigError("[logging] to_file und stdout sind beide aus: kein Log")
    _validate_cameras(config.cameras, config.server.max_clock_offset)


def build_config(
    raw: dict[str, Any],
    env: dict[str, str] | None = None,
    base_dir: Path = PROJECT_ROOT,
    source: Path | None = None,
) -> CompanionConfig:
    """Erzeugt eine geprüfte Konfiguration aus Rohdaten und Umgebung."""
    raw = dict(raw)
    cameras = _build_cameras(raw.pop("cameras", []))
    unknown = set(raw) - set(_SECTIONS)
    if unknown:
        raise ConfigError(f"Unbekannte Abschnitte: {sorted(unknown)}")

    merged = {name: dict(raw.get(name, {})) for name in _SECTIONS}
    for section, values in merged.items():
        if not isinstance(values, dict):
            raise ConfigError(f"[{section}] muss eine Tabelle sein")

    for var, (section, key) in ENV_OVERRIDES.items():
        if env and var in env and env[var] != "":
            merged[section][key] = env[var]

    config = CompanionConfig(
        **{name: _build_section(name, values) for name, values in merged.items()},
        cameras=cameras,
        base_dir=base_dir,
        source=source,
    )
    _validate(config)
    return config


def load_config(
    path: str | Path | None = None,
    env: dict[str, str] | None = None,
) -> CompanionConfig:
    """Lädt die Konfiguration von Datei und Umgebung.

    Ohne Pfad wird ``COMPANION_CONFIG`` und danach ``config/local.toml`` genutzt.
    """
    env = dict(os.environ) if env is None else env

    if path is None:
        path = env.get("COMPANION_CONFIG") or DEFAULT_CONFIG
    path = Path(path)

    if not path.is_file():
        raise ConfigError(
            f"Konfigurationsdatei nicht gefunden: {path}. "
            "Beispiele liegen in config/ (z. B. nord2-01.toml)."
        )

    try:
        with path.open("rb") as handle:
            raw = tomllib.load(handle)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path}: ungültiges TOML: {error}") from error

    # Relative Pfade (z. B. logs/) beziehen sich auf den Projektordner, also den
    # Ordner über config/. COMPANION_HOME überschreibt das.
    base_dir = Path(env.get("COMPANION_HOME") or path.resolve().parent.parent)
    return build_config(raw, env=env, base_dir=base_dir, source=path)
