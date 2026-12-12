"""Tests der Kalibrierung (M1.5): Vorlage, Auswahl der Ansichten, OpenCV-Teil.

Der OpenCV-Teil nutzt synthetische Ansichten (bekannte Kamera, berechnete
Eckpunkte) und läuft nur, wenn OpenCV installiert ist.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from companion.perception import calibrate as cal
from companion.perception.board import Board
from companion.perception.camera_model import CalibrationError, CameraIntrinsics

TRUE = CameraIntrinsics(
    900.0, 905.0, 645.0, 355.0, 1280, 720, (0.08, -0.15, 0.0005, -0.0004, 0.05)
)


# -- Vorlage ------------------------------------------------------------------


def test_board_svg_has_real_size_and_squares():
    board = Board(9, 6, 25)
    root = ET.fromstring(board.svg())
    assert root.get("width") == "297mm" and root.get("height") == "210mm"
    squares = [e for e in root.iter() if e.tag.endswith("rect")][1:]
    assert len(squares) == 35  # 10×7 Felder, jedes zweite schwarz
    assert {e.get("width") for e in squares} == {"25"}
    assert board.size_mm == (250, 175)


def test_board_rejects_bad_layouts():
    for args in ((6, 6, 25), (2, 5, 25), (9, 6, 0)):
        with pytest.raises(ValueError):
            Board(*args)
    with pytest.raises(ValueError, match="passt nicht"):
        Board(9, 6, 40).svg()


def test_board_cli_writes_file(tmp_path, capsys):
    from companion.perception import board

    assert board.main(["--out", str(tmp_path)]) == 0
    path = tmp_path / "schachbrett-9x6-25mm.svg"
    assert path.is_file()
    assert str(path) in capsys.readouterr().out


# -- Auswahl der Ansichten -------------------------------------------------------


def grid(x0, y0, step, cols=9, rows=6, skew=0.0):
    return [
        (x0 + c * step * (1 + skew * r), y0 + r * step)
        for r in range(rows)
        for c in range(cols)
    ]


def test_selector_skips_similar_views_and_respects_interval():
    selector = cal.ViewSelector((1280, 720), 9)
    assert selector.offer(grid(100, 100, 40), now=0.0)
    assert not selector.offer(grid(105, 102, 40), now=5.0)  # fast gleich
    assert not selector.offer(grid(800, 400, 40), now=0.5)  # zu früh
    assert selector.offer(grid(800, 400, 40), now=2.0)
    assert selector.offer(grid(105, 102, 40, skew=0.3), now=4.0)  # schräg
    assert len(selector.views) == 3


def test_selector_coverage_hint():
    selector = cal.ViewSelector((1200, 900), 9)
    selector.offer(grid(50, 50, 30), now=0)
    assert "oben" in selector.hint() and "Mitte" in selector.hint()
    for i, (x, y) in enumerate(
        [
            (450, 50),
            (850, 50),
            (50, 380),
            (450, 380),
            (850, 380),
            (50, 720),
            (450, 720),
            (850, 720),
        ]
    ):
        selector.offer(grid(x, y, 30), now=10 + 2 * i)
    assert selector.coverage() == {(x, y) for x in range(3) for y in range(3)}
    assert "abgedeckt" in selector.hint()


def test_collect_stops_at_wanted_views():
    frames = [SimpleNamespace(size=(1280, 720), rgb=i) for i in range(10)]
    positions = [grid(100 + 100 * i, 100, 40) for i in range(10)]
    clock = iter(range(0, 100, 2)).__next__
    messages = []
    selector = cal.collect(
        frames,
        Board(),
        3,
        60,
        lambda rgb: positions[rgb],
        clock=clock,
        report=messages.append,
    )
    assert len(selector.views) == 3
    assert messages[-1].startswith("Ansicht 3/3")


def test_default_out_uses_sensor_name(tmp_path):
    path = cal.default_out("nord2-02/camera", tmp_path)
    assert path == tmp_path / "runtime/calibration/nord2-02-camera.json"


# -- OpenCV ---------------------------------------------------------------------


def synthetic_views(cv2, np, board, count=15):
    objects = cal.board_points(np, board)
    matrix = np.array([[TRUE.fx, 0, TRUE.cx], [0, TRUE.fy, TRUE.cy], [0, 0, 1]])
    dist = np.array(TRUE.distortion)
    views = []
    rng = np.random.default_rng(3)
    for _ in range(count):
        rvec = rng.uniform(-0.5, 0.5, 3)
        tvec = np.array(
            [rng.uniform(-0.2, 0.05), rng.uniform(-0.15, 0.0), rng.uniform(0.5, 1.2)]
        )
        points, _ = cv2.projectPoints(objects, rvec, tvec, matrix, dist)
        views.append([(float(x), float(y)) for x, y in points.reshape(-1, 2)])
    return views


def test_calibrate_recovers_known_camera():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    board = Board()
    camera, errors = cal.calibrate(
        cv2, np, synthetic_views(cv2, np, board), (1280, 720), board
    )
    assert camera.fx == pytest.approx(TRUE.fx, rel=0.01)
    assert camera.fy == pytest.approx(TRUE.fy, rel=0.01)
    assert camera.cx == pytest.approx(TRUE.cx, abs=3)
    assert camera.meta["rms_px"] < 0.01
    assert max(errors) < 0.01


def test_calibrate_needs_enough_views():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    with pytest.raises(CalibrationError):
        cal.calibrate(cv2, np, [grid(0, 0, 10)] * 3, (640, 480), Board())


def test_board_distance_matches_geometry():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    board = Board()
    objects = cal.board_points(np, board)
    center = np.array([0.1, 0.0625, 0.0])  # Mitte des 8×5-Feld-Rasters
    tvec = np.array([0.0, 0.0, 1.5]) - center
    matrix = np.array([[TRUE.fx, 0, TRUE.cx], [0, TRUE.fy, TRUE.cy], [0, 0, 1]])
    points, _ = cv2.projectPoints(
        objects, np.zeros(3), tvec, matrix, np.array(TRUE.distortion)
    )
    corners = [(float(x), float(y)) for x, y in points.reshape(-1, 2)]
    assert cal.board_distance(cv2, np, corners, TRUE, board) == pytest.approx(
        1.5, rel=1e-4
    )


def test_find_corners_on_rendered_board():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    board = Board()
    square = 40
    image = np.full((480, 640), 255, np.uint8)
    for r in range(board.rows + 1):
        for c in range(board.cols + 1):
            if (r + c) % 2 == 0:
                x, y = 60 + c * square, 60 + r * square
                image[y : y + square, x : x + square] = 0
    rgb = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)
    corners = cal.find_corners(cv2, np, rgb, board)
    assert corners is not None and len(corners) == 54
    xs = sorted({round(x) for x, _ in corners})
    assert xs[0] == 100 and xs[-1] == 420
    assert cal.find_corners(cv2, np, np.zeros_like(rgb), board) is None


def test_calibration_file_roundtrip_with_meta(tmp_path):
    camera = CameraIntrinsics.from_dict(
        {
            **TRUE.to_dict(),
            "meta": {
                "sensor": "nord2-02/camera",
                "calibrated_at": datetime.now(UTC).isoformat(),
            },
        }
    )
    path = tmp_path / "c.json"
    camera.save(path)
    assert CameraIntrinsics.load(path).meta["sensor"] == "nord2-02/camera"
    assert not math.isnan(CameraIntrinsics.load(path).fx)
