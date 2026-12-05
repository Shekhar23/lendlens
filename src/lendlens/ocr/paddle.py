"""PaddleOCR backend. Gives a real recognition score for every text box."""

from __future__ import annotations

import tempfile
from pathlib import Path

from .base import BackendUnavailable, OCRDocument, OCRLine, group_boxes_into_lines
from .render import render_pages


class PaddleBackend:
    name = "paddle"

    def __init__(self, lang: str = "en"):
        try:
            from paddleocr import PaddleOCR
        except ImportError as e:
            raise BackendUnavailable("PaddleOCR not installed: pip install 'lendlens[paddle]'") from e
        try:  # PaddleOCR 3.x
            self._ocr = PaddleOCR(
                lang=lang,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=True,
            )
            self._v3 = True
        except TypeError:  # PaddleOCR 2.x
            self._ocr = PaddleOCR(lang=lang, use_angle_cls=True, show_log=False)
            self._v3 = False

    def _boxes(self, image_path: str):
        boxes = []
        if self._v3:
            for res in self._ocr.predict(image_path):
                for text, score, poly in zip(res["rec_texts"], res["rec_scores"], res["rec_polys"]):
                    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
                    boxes.append((text, float(score), (min(xs), min(ys), max(xs), max(ys))))
        else:
            for page in self._ocr.ocr(image_path, cls=True) or []:
                for poly, (text, score) in page or []:
                    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
                    boxes.append((text, float(score), (min(xs), min(ys), max(xs), max(ys))))
        return boxes

    def read(self, path: Path) -> OCRDocument:
        lines: list[OCRLine] = []
        with tempfile.TemporaryDirectory() as tmp:
            pages = render_pages(path, Path(tmp))
            for page_no, image_path in enumerate(pages, start=1):
                lines.extend(group_boxes_into_lines(self._boxes(str(image_path)), page_no))
        return OCRDocument(lines=lines, backend=self.name, page_count=len(pages))
