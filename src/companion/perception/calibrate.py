"""Kamera-Kalibrierung mit Schachbrett (M1.5), läuft in Debian-proot (OpenCV).

``python -m companion.perception.calibrate`` liest den Kamerastrom, sucht das
Schachbrett (Vorlage: ``python -m companion.perception.board``), sammelt
verschiedene Ansichten und berechnet Brennweite, Bildmitte und Verzerrung.
Ergebnis: ``runtime/calibration/<sensor>.json`` (``CameraIntrinsics``).

``--verify`` lädt eine Kalibrierung und meldet laufend den Abstand des
Bretts zur Kamera. Mit dem Maßband nachgemessen zeigt das, ob die
Kalibrierung stimmt.

Es werden keine Bilder gespeichert, nur die gefundenen Eckpunkte im Speicher
(CLAUDE.md §8). Kalibriert wird in der vollen Auflösung des Stroms; für
kleinere Bilder rechnet ``CameraIntrinsics.scaled`` um.
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from companion.core.events import utc_now

from .board import Board
from .camera_model import CalibrationError, CameraIntrinsics
from .sources import SourceError, import_cv, open_frame_source

log = logging.getLogger("companion.perception.calibrate")

GRID = 3  # Bild in 3×3 Felder für den Hinweis zur Abdeckung
RMS_GOOD = 1.0  # Pixel; darüber Warnung

Corners = list[tuple[float, float]]


# -- Auswahl der Ansichten (ohne OpenCV testbar) ------------------------------


def _center(corners: Corners) -> tuple[float, float]:
    xs, ys = zip(*corners, strict=True)
    return sum(xs) / len(xs), sum(ys) / len(ys)


def _extent(corners: Corners) -> float:
    xs, ys = zip(*corners, strict=True)
    return math.hypot(max(xs) - min(xs), max(ys) - min(ys))


def _tilt(corners: Corners, cols: int) -> tuple[float, float]:
    """Verhältnis gegenüberliegender Kanten: ≠ 1 heißt schräg gehalten."""
    rows = len(corners) // cols
    top = math.dist(corners[0], corners[cols - 1])
    bottom = math.dist(corners[(rows - 1) * cols], corners[-1])
    left = math.dist(corners[0], corners[(rows - 1) * cols])
    right = math.dist(corners[cols - 1], corners[-1])
    return top / max(bottom, 1e-6), left / max(right, 1e-6)


@dataclass
class ViewSelector:
    """Nimmt nur Ansichten, die sich von den bisherigen deutlich unterscheiden."""

    image_size: tuple[int, int]
    cols: int
    min_shift: float = 0.08  # Anteil der Bilddiagonale
    min_interval: float = 1.0
    views: list[Corners] = field(default_factory=list)
    _last_time: float = float("-inf")

    @property
    def diagonal(self) -> float:
        return math.hypot(*self.image_size)

    def differs(self, corners: Corners) -> bool:
        center, extent = _center(corners), _extent(corners)
        tilt = _tilt(corners, self.cols)
        for view in self.views:
            near = math.dist(center, _center(view)) < self.min_shift * self.diagonal
            same_size = abs(extent - _extent(view)) < self.min_shift * self.diagonal
            other = _tilt(view, self.cols)
            same_tilt = (
                abs(tilt[0] - other[0]) < 0.08 and abs(tilt[1] - other[1]) < 0.08
            )
            if near and same_size and same_tilt:
                return False
        return True

    def offer(self, corners: Corners, now: float) -> bool:
        if now - self._last_time < self.min_interval or not self.differs(corners):
            return False
        self.views.append(corners)
        self._last_time = now
        return True

    def coverage(self) -> set[tuple[int, int]]:
        width, height = self.image_size
        cells = set()
        for view in self.views:
            for x, y in view:
                cells.add(
                    (
                        min(int(x / width * GRID), GRID - 1),
                        min(int(y / height * GRID), GRID - 1),
                    )
                )
        return cells

    def hint(self) -> str:
        missing = [
            (cx, cy)
            for cy in range(GRID)
            for cx in range(GRID)
            if (cx, cy) not in self.coverage()
        ]
        if not missing:
            return "Bild ist abgedeckt; Brett weiter schräg und näher/weiter halten."
        names = {0: "links", 1: "Mitte", 2: "rechts"}
        rows = {0: "oben", 1: "Mitte", 2: "unten"}
        cx, cy = missing[0]
        return f"Brett auch {rows[cy]} {names[cx]} ins Bild halten."


# -- OpenCV-Teil ----------------------------------------------------------------


def board_points(np, board: Board):
    """3D-Eckpunkte des Bretts in Metern (z = 0)."""
    points = np.zeros((board.rows * board.cols, 3), np.float32)
    grid = np.mgrid[0 : board.cols, 0 : board.rows].T.reshape(-1, 2)
    points[:, :2] = grid * (board.square_mm / 1000.0)
    return points


def find_corners(cv2, np, rgb, board: Board) -> Corners | None:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    flags = (
        cv2.CALIB_CB_ADAPTIVE_THRESH
        + cv2.CALIB_CB_NORMALIZE_IMAGE
        + cv2.CALIB_CB_FAST_CHECK
    )
    found, corners = cv2.findChessboardCorners(gray, (board.cols, board.rows), flags)
    if not found:
        return None
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.001)
    corners = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1), criteria)
    return [(float(x), float(y)) for x, y in corners.reshape(-1, 2)]


def calibrate(
    cv2, np, views: Sequence[Corners], image_size: tuple[int, int], board: Board
) -> tuple[CameraIntrinsics, list[float]]:
    """Berechnet die Intrinsik; zweite Rückgabe: Fehler je Ansicht (Pixel)."""
    if len(views) < 5:
        raise CalibrationError("Mindestens 5 Ansichten nötig.")
    objects = [board_points(np, board)] * len(views)
    images = [np.array(v, np.float32).reshape(-1, 1, 2) for v in views]
    rms, matrix, dist, rvecs, tvecs = cv2.calibrateCamera(
        objects, images, image_size, None, None
    )
    errors = []
    for obj, img, rvec, tvec in zip(objects, images, rvecs, tvecs, strict=True):
        projected, _ = cv2.projectPoints(obj, rvec, tvec, matrix, dist)
        errors.append(
            float(cv2.norm(img, projected, cv2.NORM_L2) / math.sqrt(len(obj)))
        )
    width, height = image_size
    camera = CameraIntrinsics(
        fx=float(matrix[0, 0]),
        fy=float(matrix[1, 1]),
        cx=float(matrix[0, 2]),
        cy=float(matrix[1, 2]),
        width=width,
        height=height,
        distortion=tuple(float(v) for v in dist.ravel()[:5]),
        meta={"rms_px": round(float(rms), 4), "views": len(views)},
    )
    return camera, errors


def board_distance(cv2, np, corners: Corners, camera: CameraIntrinsics, board: Board):
    """Abstand Kamera → Brettmitte in Metern (solvePnP)."""
    matrix = np.array(
        [[camera.fx, 0, camera.cx], [0, camera.fy, camera.cy], [0, 0, 1]], np.float64
    )
    dist = np.array(camera.distortion, np.float64)
    image = np.array(corners, np.float64).reshape(-1, 1, 2)
    ok, rvec, tvec = cv2.solvePnP(board_points(np, board), image, matrix, dist)
    if not ok:
        return None
    rotation, _ = cv2.Rodrigues(rvec)
    width_m, height_m = (
        (board.cols - 1) * board.square_mm / 1000,
        (board.rows - 1) * board.square_mm / 1000,
    )
    center = rotation @ np.array([width_m / 2, height_m / 2, 0.0]) + tvec.ravel()
    return float(np.linalg.norm(center))


# -- Ablauf ---------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m companion.perception.calibrate",
        description="Kamera mit Schachbrett kalibrieren (keine Bilder gespeichert).",
    )
    parser.add_argument("--source", default="http://127.0.0.1:8080/video")
    parser.add_argument("--sensor", default="camera", help="z. B. nord2-02/camera")
    parser.add_argument("--cols", type=int, default=9, help="Innenecken je Zeile")
    parser.add_argument("--rows", type=int, default=6, help="Innenecken je Spalte")
    parser.add_argument(
        "--square-mm", type=float, default=25.0, help="nachgemessene Feldgröße"
    )
    parser.add_argument("--views", type=int, default=20, help="Anzahl Ansichten")
    parser.add_argument("--timeout", type=float, default=600.0, help="Sekunden")
    parser.add_argument(
        "--out", help="Zieldatei (Standard runtime/calibration/<sensor>.json)"
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Kalibrierung laden und Abstand des Bretts melden",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


def default_out(sensor: str, root: Path) -> Path:
    return root / "runtime" / "calibration" / (sensor.replace("/", "-") + ".json")


def collect(
    frames,
    board: Board,
    wanted: int,
    timeout: float,
    detect: Callable[[Any], Corners | None],
    clock: Callable[[], float] = time.monotonic,
    report: Callable[[str], None] = print,
) -> ViewSelector | None:
    selector: ViewSelector | None = None
    started = last_hint = clock()
    for frame in frames:
        now = clock()
        if now - started > timeout:
            report(
                f"Zeit abgelaufen, {len(selector.views) if selector else 0} Ansichten."
            )
            break
        if selector is None:
            selector = ViewSelector(frame.size, board.cols)
        corners = detect(frame.rgb)
        if corners is not None and selector.offer(corners, now):
            report(f"Ansicht {len(selector.views)}/{wanted}. {selector.hint()}")
            if len(selector.views) >= wanted:
                break
        elif now - last_hint >= 5:
            state = "Brett erkannt, andere Lage" if corners else "kein Brett im Bild"
            report(f"… {state}. {selector.hint()}")
            last_hint = now
    return selector


def run(args, root: Path, report: Callable[[str], None] = print) -> int:
    try:
        board = Board(args.cols, args.rows, args.square_mm)
        cv2, np = import_cv()
        source = open_frame_source(args.source, None)
        source.open()
    except (ValueError, SourceError) as error:
        report(f"Fehler: {error}")
        return 2
    out = Path(args.out) if args.out else default_out(args.sensor, root)
    try:
        if args.verify:
            return verify(cv2, np, source, board, out, report)
        report(
            f"Schachbrett {board.cols}×{board.rows}, Feld {board.square_mm:g} mm. "
            "Brett langsam bewegen: Mitte, Ecken, nah, fern, schräg."
        )
        selector = collect(
            source.frames(),
            board,
            args.views,
            args.timeout,
            lambda rgb: find_corners(cv2, np, rgb, board),
            report=report,
        )
    finally:
        source.close()
    if selector is None or len(selector.views) < 5:
        report("Zu wenige Ansichten, keine Kalibrierung gespeichert.")
        return 1
    try:
        camera, errors = calibrate(cv2, np, selector.views, selector.image_size, board)
    except (CalibrationError, cv2.error) as error:
        report(f"Kalibrierung fehlgeschlagen: {error}")
        return 1
    camera = CameraIntrinsics.from_dict(
        {
            **camera.to_dict(),
            "meta": {
                **camera.meta,
                "sensor": args.sensor,
                "calibrated_at": utc_now(),
                "board": f"{board.cols}x{board.rows} {board.square_mm:g} mm",
                "source": args.source,
                "view_errors_px": [round(e, 3) for e in errors],
            },
        }
    )
    camera.save(out)
    fov = camera.fov_deg()
    report(
        f"Gespeichert: {out}\n"
        f"Bild {camera.width}×{camera.height}, "
        f"fx {camera.fx:.1f}, fy {camera.fy:.1f}, "
        f"Mitte {camera.cx:.1f}/{camera.cy:.1f}, "
        f"Bildwinkel {fov[0]:.1f}°×{fov[1]:.1f}°, "
        f"Fehler {camera.meta['rms_px']:.2f} px"
    )
    if camera.meta["rms_px"] > RMS_GOOD:
        report(
            f"Warnung: Fehler über {RMS_GOOD} px. Brett flach aufkleben, Fokus "
            "festsetzen und erneut kalibrieren."
        )
    return 0


def verify(cv2, np, source, board: Board, path: Path, report) -> int:
    try:
        camera = CameraIntrinsics.load(path)
    except CalibrationError as error:
        report(f"Fehler: {error}")
        return 2
    report(f"Kalibrierung {path} geladen. Abstand Kamera → Brettmitte (Strg+C endet):")
    last = 0.0
    try:
        for frame in source.frames():
            if frame.size != (camera.width, camera.height):
                cam = camera.scaled(*frame.size)
            else:
                cam = camera
            corners = find_corners(cv2, np, frame.rgb, board)
            now = time.monotonic()
            if corners is None or now - last < 1.0:
                continue
            distance = board_distance(cv2, np, corners, cam, board)
            if distance is not None:
                report(f"{distance:.3f} m")
                last = now
    except KeyboardInterrupt:
        pass
    except CalibrationError as error:
        report(f"Fehler: {error}")
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        stream=sys.stderr,
        format="%(levelname)s %(name)s: %(message)s",
    )
    root = Path(__file__).resolve().parents[3]
    if not (root / "pyproject.toml").is_file():
        root = Path.cwd()
    return run(args, root, report=lambda text: print(text, flush=True))


if __name__ == "__main__":
    raise SystemExit(main())
