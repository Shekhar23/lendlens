"""Backend-neutral OCR output: lines of text with a confidence and page number."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass
class OCRLine:
    text: str
    confidence: float
    page: int  # 1-based
    # (x0, y0, x1, y1) in page pixels/points, top-left origin, when the backend gives one.
    bbox: tuple[float, float, float, float] | None = None


@dataclass
class OCRDocument:
    lines: list[OCRLine]
    backend: str
    page_count: int
    notes: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)

    @property
    def mean_confidence(self) -> float:
        if not self.lines:
            return 0.0
        return sum(line.confidence for line in self.lines) / len(self.lines)


class OCRBackend(Protocol):
    name: str

    def read(self, path: Path) -> OCRDocument: ...


class BackendUnavailable(RuntimeError):
    pass


def group_boxes_into_lines(
    boxes: list[tuple[str, float, tuple[float, float, float, float]]], page: int
) -> list[OCRLine]:
    """Merge word/phrase boxes that share a baseline into reading-order lines.

    OCR engines such as PaddleOCR return one box per detected text region; the
    extractors want "Label: value" on one line, so boxes whose vertical centres
    are within half a box height are joined left-to-right. A line's confidence
    is the lowest confidence of its boxes: one bad token is enough to doubt it.
    """
    boxes = sorted(boxes, key=lambda b: ((b[2][1] + b[2][3]) / 2, b[2][0]))
    rows: list[list[tuple[str, float, tuple[float, float, float, float]]]] = []
    for box in boxes:
        y_mid = (box[2][1] + box[2][3]) / 2
        height = box[2][3] - box[2][1]
        if rows:
            last = rows[-1]
            last_mid = sum((b[2][1] + b[2][3]) / 2 for b in last) / len(last)
            if abs(y_mid - last_mid) <= max(height, 1) / 2:
                last.append(box)
                continue
        rows.append([box])

    lines = []
    for row in rows:
        row.sort(key=lambda b: b[2][0])
        lines.append(
            OCRLine(
                text="  ".join(b[0] for b in row),
                confidence=min(b[1] for b in row),
                page=page,
                bbox=(
                    min(b[2][0] for b in row),
                    min(b[2][1] for b in row),
                    max(b[2][2] for b in row),
                    max(b[2][3] for b in row),
                ),
            )
        )
    return lines
