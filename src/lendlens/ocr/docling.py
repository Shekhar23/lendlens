"""Docling backend: layout-aware conversion with OCR for scans and photos.

Docling returns text items (paragraphs, key-value lines) and tables with page
provenance. Confidence per line comes from the OCR cells underneath the item
when Docling exposes them; otherwise from Docling's per-page confidence report
(``ocr_score``, then ``parse_score``); text read from a PDF text layer scores 1.0.
"""

from __future__ import annotations

import math
from pathlib import Path

from .base import BackendUnavailable, OCRDocument, OCRLine
from .render import IMAGE_SUFFIXES


def _finite(x) -> float | None:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x > 0 else None


class DoclingBackend:
    name = "docling"

    def __init__(self):
        try:
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import PdfPipelineOptions
            from docling.document_converter import DocumentConverter, ImageFormatOption, PdfFormatOption
        except ImportError as e:
            raise BackendUnavailable("Docling not installed: pip install 'lendlens[docling]'") from e

        opts = PdfPipelineOptions()
        opts.do_ocr = True
        opts.do_table_structure = True
        self._converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=opts),
                InputFormat.IMAGE: ImageFormatOption(pipeline_options=opts),
            }
        )

    def read(self, path: Path) -> OCRDocument:
        result = self._converter.convert(str(path))
        doc = result.document
        is_image = path.suffix.lower() in IMAGE_SUFFIXES
        page_scores = self._page_scores(result)
        ocr_cells = self._ocr_cells(result)

        lines: list[OCRLine] = []
        for item, _level in doc.iterate_items():
            prov = item.prov[0] if getattr(item, "prov", None) else None
            page_no = prov.page_no if prov else 1
            bbox = None
            if prov is not None:
                page_h = doc.pages[page_no].size.height if page_no in doc.pages else None
                b = prov.bbox.to_top_left_origin(page_h) if page_h else prov.bbox
                bbox = (b.l, b.t, b.r, b.b)

            if hasattr(item, "data") and hasattr(item.data, "grid"):  # TableItem
                texts = [" ".join(c.text for c in row if c.text).strip() for row in item.data.grid]
            elif getattr(item, "text", None):
                texts = [t for t in item.text.splitlines()]
            else:
                continue

            conf = self._confidence(page_no, bbox, ocr_cells, page_scores, is_image)
            lines.extend(OCRLine(text=t.strip(), confidence=conf, page=page_no, bbox=bbox) for t in texts if t.strip())

        if not lines:
            raise BackendUnavailable(f"Docling found no text in {path.name}")
        notes = [f"page {p} score {s:.3f}" for p, s in sorted(page_scores.items())]
        return OCRDocument(lines=lines, backend=self.name, page_count=max(len(doc.pages), 1), notes=notes)

    @staticmethod
    def _page_scores(result) -> dict[int, float]:
        """Docling's ConfidenceReport, when present (docling >= 2.30)."""
        scores: dict[int, float] = {}
        report = getattr(result, "confidence", None)
        for page_no, page in (getattr(report, "pages", None) or {}).items():
            score = _finite(getattr(page, "ocr_score", None)) or _finite(getattr(page, "parse_score", None))
            if score is not None:
                scores[int(page_no)] = score
        return scores

    @staticmethod
    def _ocr_cells(result) -> dict[int, list[tuple[tuple[float, float, float, float], float]]]:
        """Per-cell OCR confidences from the layout clusters Docling assembled on each page."""
        cells: dict[int, list] = {}
        for page in getattr(result, "pages", None) or []:
            assembled = getattr(page, "assembled", None)
            for element in getattr(assembled, "elements", None) or []:
                cluster = getattr(element, "cluster", None)
                for cell in getattr(cluster, "cells", None) or []:
                    conf = _finite(getattr(cell, "confidence", None))
                    if conf is None or not getattr(cell, "from_ocr", False):
                        continue
                    r = cell.rect.to_bounding_box().to_top_left_origin(page.size.height)
                    cells.setdefault(page.page_no, []).append(((r.l, r.t, r.r, r.b), conf))
        return cells

    @staticmethod
    def _confidence(page_no, bbox, ocr_cells, page_scores, is_image) -> float:
        if bbox and page_no in ocr_cells:
            hits = [
                conf
                for (l, t, r, b), conf in ocr_cells[page_no]
                if l < bbox[2] and r > bbox[0] and t < bbox[3] and b > bbox[1]
            ]
            if hits:
                return round(min(hits), 4)
        if page_no in page_scores:
            return round(page_scores[page_no], 4)
        # No OCR involved: text came from the PDF's own text layer.
        return 0.9 if is_image else 1.0
