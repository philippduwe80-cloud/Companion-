"""Protokoll und Skelett-Bilder für die Pose-Messung (nur Test/Diagnose).

``--protocol`` schreibt eine JSON-Zeile je Bild: wann, wie schnell, wie viele
Personen und alle 33 Punkte mit Sichtbarkeit. ``--snapshot-every N``
speichert jedes N-te Bild mit eingezeichnetem Skelett als JPEG; zusammen mit
``--protocol`` gibt es dann auch nur für diese Bilder eine Protokollzeile,
passend zu den JPEGs.

Achtung Datenschutz (CLAUDE.md §8): Die Bilder zeigen die Kamera-Szene und
sind nur für die Prüfung gedacht – nach der Auswertung löschen.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from companion.perception.schema import POSE_LANDMARK_NAMES, Pose

log = logging.getLogger(__name__)

# Linien des Skeletts (Indizes wie POSE_LANDMARK_NAMES).
SKELETON: tuple[tuple[int, int], ...] = (
    (0, 1), (1, 2), (2, 3), (3, 7), (0, 4), (4, 5), (5, 6), (6, 8),
    (9, 10),
    (11, 12), (11, 13), (13, 15), (15, 17), (15, 19), (15, 21), (17, 19),
    (12, 14), (14, 16), (16, 18), (16, 20), (16, 22), (18, 20),
    (11, 23), (12, 24), (23, 24),
    (23, 25), (25, 27), (27, 29), (29, 31), (27, 31),
    (24, 26), (26, 28), (28, 30), (30, 32), (28, 32),
)  # fmt: skip

VISIBLE = 0.5  # ab dieser Sichtbarkeit gilt ein Punkt als gesehen


def pose_summary(pose: Pose) -> dict[str, Any]:
    """Kurzbeschreibung einer erkannten Person für das Protokoll."""
    seen = [p for p in pose.landmarks if p.visibility >= VISIBLE]
    summary: dict[str, Any] = {
        "visible_points": len(seen),
        "visibility_mean": round(
            sum(p.visibility for p in pose.landmarks) / len(pose.landmarks), 3
        ),
        # Rahmen um die gesehenen Punkte, normiert (x0, y0, x1, y1).
        "bbox": [
            round(min(p.x for p in seen), 3),
            round(min(p.y for p in seen), 3),
            round(max(p.x for p in seen), 3),
            round(max(p.y for p in seen), 3),
        ]
        if seen
        else None,
        "points": {
            name: [round(p.x, 3), round(p.y, 3), round(p.visibility, 2)]
            for name, p in zip(POSE_LANDMARK_NAMES, pose.landmarks, strict=True)
        },
    }
    return summary


def draw_skeleton(cv2, bgr, poses: list[Pose], caption: str):
    """Zeichnet Skelette und eine Beschriftung in eine Kopie des Bildes."""
    image = bgr.copy()
    height, width = image.shape[:2]

    def pixel(point):
        return int(round(point.x * width)), int(round(point.y * height))

    for pose in poses:
        points = pose.landmarks
        for start, end in SKELETON:
            a, b = points[start], points[end]
            if min(a.visibility, b.visibility) >= VISIBLE:
                color = (0, 255, 0)  # grün: beide Punkte gesehen
            else:
                color = (0, 160, 255)  # orange: geschätzt
            cv2.line(image, pixel(a), pixel(b), color, 2, cv2.LINE_AA)
        for point in points:
            color = (0, 255, 0) if point.visibility >= VISIBLE else (0, 160, 255)
            cv2.circle(image, pixel(point), 4, color, -1, cv2.LINE_AA)
    cv2.rectangle(image, (0, 0), (width, 26), (0, 0, 0), -1)
    cv2.putText(
        image, caption, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1
    )
    return image


class PoseRecorder:
    """Schreibt Protokoll und Skelett-Bilder in einen eigenen Ordner."""

    def __init__(
        self,
        out_dir: Path,
        protocol: bool,
        snapshot_every: int,
        cv2=None,
    ):
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        self.directory = out_dir / f"pose-{stamp}"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.snapshot_every = snapshot_every
        self.cv2 = cv2
        self.snapshots = 0
        self.frames = 0
        self._file = (
            (self.directory / "protocol.jsonl").open("w", encoding="utf-8")
            if protocol
            else None
        )
        if snapshot_every:
            log.warning(
                "Skelett-Bilder werden gespeichert: %s (nach der Prüfung löschen)",
                self.directory,
            )

    def __call__(
        self, index: int, rgb, poses: list[Pose], detect_ms: float, t_s: float
    ) -> None:
        self.frames += 1
        selected = not self.snapshot_every or index % self.snapshot_every == 0
        if self._file is not None and selected:
            record = {
                "frame": index,
                "t_s": round(t_s, 3),
                "detect_ms": round(detect_ms, 1),
                "persons": len(poses),
                "poses": [pose_summary(pose) for pose in poses],
            }
            self._file.write(json.dumps(record, ensure_ascii=False) + "\n")
        if self.snapshot_every and selected and self.cv2 is not None:
            self._snapshot(index, rgb, poses, detect_ms)

    def _snapshot(self, index, rgb, poses, detect_ms) -> None:
        cv2 = self.cv2
        caption = f"Bild {index}  {detect_ms:.0f} ms  Personen: {len(poses)}"
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        image = draw_skeleton(cv2, bgr, poses, caption)
        path = self.directory / f"frame_{index:05d}.jpg"
        if not cv2.imwrite(str(path), image):
            log.warning("Bild nicht gespeichert: %s", path)
            return
        self.snapshots += 1

    def close(self) -> dict[str, Any]:
        if self._file is not None:
            self._file.close()
        return {
            "directory": str(self.directory),
            "protocol": self._file is not None,
            "snapshots": self.snapshots,
        }
