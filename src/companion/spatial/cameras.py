"""Kameras aus der Konfiguration (``[[cameras]]``) → Lage und ``camera.info``."""

from __future__ import annotations

from companion.config import CameraConfig
from companion.core.events import utc_now
from companion.perception.schema import CameraInfo

from .transform import CameraTransform


def camera_key(node_id: str, camera: str) -> str:
    """Volle Kennung einer Kamera im Gerätenetz: ``<knoten>/<kamera>``."""
    return f"{node_id}/{camera}"


def transform_from_config(node_id: str, camera: CameraConfig) -> CameraTransform | None:
    """Lage laut Konfiguration oder ``None``, wenn nicht eingemessen."""
    if not camera.has_pose:
        return None
    return CameraTransform(
        camera=camera_key(node_id, camera.id),
        position=camera.position,
        orientation=camera.orientation,
        valid_from=camera.pose_since or None,
    )


def camera_info(node_id: str, camera: CameraConfig) -> CameraInfo:
    transform = transform_from_config(node_id, camera)
    data = None
    if transform is not None:
        data = transform.to_dict()
        data.pop("camera")
    return CameraInfo(
        sensor=camera_key(node_id, camera.id),
        captured_at=utc_now(),
        camera=camera.id,
        role=camera.role,
        kind=camera.kind,
        fov_h_deg=camera.fov_h_deg,
        fov_v_deg=camera.fov_v_deg,
        transform=data,
    )
