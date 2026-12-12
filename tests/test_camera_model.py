"""Tests des Kameramodells (M1.5) mit synthetischen Daten."""

from __future__ import annotations

import math

import pytest

from companion.perception.camera_model import CalibrationError, CameraIntrinsics

# Typische Handywerte (1280×720, leichte Tonnenverzerrung).
PHONE = CameraIntrinsics(
    fx=1000.0,
    fy=1002.0,
    cx=641.5,
    cy=358.0,
    width=1280,
    height=720,
    distortion=(0.12, -0.25, 0.001, -0.0008, 0.1),
)

POINTS = [
    (0.0, 0.0, 2.0),
    (0.5, -0.3, 2.0),
    (-0.9, 0.4, 1.5),
    (1.2, 0.6, 3.0),
]


@pytest.mark.parametrize("point", POINTS)
def test_ray_points_back_to_projected_point(point):
    u, v = PHONE.project(point)
    ray = PHONE.pixel_to_ray(u, v)
    norm = math.sqrt(sum(c * c for c in point))
    for got, want in zip(ray, (c / norm for c in point), strict=True):
        assert got == pytest.approx(want, abs=1e-6)
    assert math.sqrt(sum(c * c for c in ray)) == pytest.approx(1.0)


@pytest.mark.parametrize("point", POINTS)
def test_pixel_and_depth_give_point(point):
    u, v = PHONE.project(point)
    for got, want in zip(PHONE.pixel_to_point(u, v, point[2]), point, strict=True):
        assert got == pytest.approx(want, abs=1e-6)


def test_ideal_camera_from_fov():
    camera = CameraIntrinsics.from_fov(640, 480, 70.0)
    assert camera.fov_deg()[0] == pytest.approx(70.0)
    right, down = camera.ray_angles(640, 240)
    assert right == pytest.approx(35.0)
    assert down == pytest.approx(0.0)
    assert camera.ray_angles(320, 240) == pytest.approx((0.0, 0.0))


def test_scaled_keeps_angles():
    small = PHONE.scaled(640, 360)
    assert small.width == 640 and small.fx == pytest.approx(500.0)
    # Gleiche Bildstelle (Pixelmitte-Konvention) → gleicher Strahl.
    u, v = 900.0, 200.0
    u2, v2 = (u + 0.5) / 2 - 0.5, (v + 0.5) / 2 - 0.5
    for a, b in zip(PHONE.pixel_to_ray(u, v), small.pixel_to_ray(u2, v2), strict=True):
        assert a == pytest.approx(b, abs=1e-9)


def test_scaled_rejects_other_aspect_ratio():
    with pytest.raises(CalibrationError):
        PHONE.scaled(640, 480)


def test_normalized_landmark_to_pixel():
    assert PHONE.normalized_to_pixel(0.5, 0.25) == (640.0, 180.0)


def test_save_and_load(tmp_path):
    path = tmp_path / "cal" / "camera.json"
    data = {**PHONE.to_dict(), "meta": {"rms": 0.3}}
    CameraIntrinsics.from_dict(data).save(path)
    loaded = CameraIntrinsics.load(path)
    assert loaded == PHONE
    assert loaded.meta == {"rms": 0.3}


def test_short_distortion_is_padded():
    camera = CameraIntrinsics(500, 500, 320, 240, 640, 480, (0.1, 0.01))
    assert camera.distortion == (0.1, 0.01, 0.0, 0.0, 0.0)


@pytest.mark.parametrize(
    "change",
    [
        {"fx": 0},
        {"fy": -1},
        {"cx": float("nan")},
        {"width": 0},
        {"distortion": (0,) * 6},
    ],
)
def test_invalid_values_rejected(change):
    values = {**PHONE.to_dict(), **change}
    values.pop("format")
    with pytest.raises(CalibrationError):
        CameraIntrinsics(**values)


def test_load_errors(tmp_path):
    with pytest.raises(CalibrationError, match="fehlt"):
        CameraIntrinsics.load(tmp_path / "nichts.json")
    bad = tmp_path / "bad.json"
    bad.write_text('{"format": 99}')
    with pytest.raises(CalibrationError, match="Format"):
        CameraIntrinsics.load(bad)
    bad.write_text('{"format": 1, "fx": 1}')
    with pytest.raises(CalibrationError, match="unvollständig"):
        CameraIntrinsics.load(bad)


def test_point_behind_camera_and_bad_depth():
    with pytest.raises(CalibrationError):
        PHONE.project((0, 0, -1))
    with pytest.raises(CalibrationError):
        PHONE.pixel_to_point(10, 10, 0)
