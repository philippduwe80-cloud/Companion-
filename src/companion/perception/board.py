"""Schachbrett-Vorlage für die Kalibrierung (M1.5) als SVG in Originalgröße.

``python -m companion.perception.board [--cols 9 --rows 6 --square-mm 25]``
schreibt ``runtime/calibration/schachbrett-<cols>x<rows>-<mm>mm.svg``.
``cols``/``rows`` zählen die Innenecken (wie OpenCV), das Brett hat also
``cols+1`` × ``rows+1`` Felder. Beim Drucken „Tatsächliche Größe“ (100 %)
wählen und ein Feld nachmessen.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

A4_LANDSCAPE_MM = (297.0, 210.0)
MIN_MARGIN_MM = 10.0


@dataclass(frozen=True)
class Board:
    cols: int = 9  # Innenecken je Zeile
    rows: int = 6  # Innenecken je Spalte
    square_mm: float = 25.0

    def __post_init__(self) -> None:
        if self.cols < 3 or self.rows < 3:
            raise ValueError("Mindestens 3×3 Innenecken.")
        if self.cols == self.rows:
            # Sonst ist die Ausrichtung des Bretts nicht eindeutig.
            raise ValueError("cols und rows müssen verschieden sein.")
        if self.square_mm <= 0:
            raise ValueError("square_mm muss > 0 sein.")

    @property
    def size_mm(self) -> tuple[float, float]:
        return (self.cols + 1) * self.square_mm, (self.rows + 1) * self.square_mm

    def fits(self, page_mm: tuple[float, float] = A4_LANDSCAPE_MM) -> bool:
        width, height = self.size_mm
        return (
            width + 2 * MIN_MARGIN_MM <= page_mm[0]
            and height + 2 * MIN_MARGIN_MM <= page_mm[1]
        )

    def file_name(self) -> str:
        return f"schachbrett-{self.cols}x{self.rows}-{self.square_mm:g}mm.svg"

    def svg(self, page_mm: tuple[float, float] = A4_LANDSCAPE_MM) -> str:
        if not self.fits(page_mm):
            raise ValueError(
                f"Brett {self.size_mm[0]:g}×{self.size_mm[1]:g} mm passt nicht "
                f"auf {page_mm[0]:g}×{page_mm[1]:g} mm."
            )
        page_w, page_h = page_mm
        width, height = self.size_mm
        x0, y0 = (page_w - width) / 2, (page_h - height) / 2
        s = self.square_mm
        squares = [
            f'<rect x="{x0 + c * s:g}" y="{y0 + r * s:g}" '
            f'width="{s:g}" height="{s:g}"/>'
            for r in range(self.rows + 1)
            for c in range(self.cols + 1)
            if (r + c) % 2 == 0
        ]
        label = (
            f"{self.cols}x{self.rows} Innenecken, Feld {s:g} mm "
            "- mit 100 % drucken und nachmessen"
        )
        return "\n".join(
            [
                '<?xml version="1.0" encoding="UTF-8"?>',
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{page_w:g}mm" '
                f'height="{page_h:g}mm" viewBox="0 0 {page_w:g} {page_h:g}">',
                f'<rect width="{page_w:g}" height="{page_h:g}" fill="white"/>',
                '<g fill="black">',
                *squares,
                "</g>",
                f'<text x="{x0:g}" y="{page_h - 3:g}" font-size="3.5" '
                f'font-family="sans-serif">{label}</text>',
                "</svg>",
                "",
            ]
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m companion.perception.board",
        description="Schachbrett-Vorlage (SVG, DIN A4 quer) für die Kalibrierung.",
    )
    parser.add_argument("--cols", type=int, default=9, help="Innenecken je Zeile")
    parser.add_argument("--rows", type=int, default=6, help="Innenecken je Spalte")
    parser.add_argument("--square-mm", type=float, default=25.0)
    parser.add_argument("--out", default="runtime/calibration", help="Zielordner")
    args = parser.parse_args(argv)
    try:
        board = Board(args.cols, args.rows, args.square_mm)
        text = board.svg()
    except ValueError as error:
        parser.error(str(error))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / board.file_name()
    path.write_text(text)
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
