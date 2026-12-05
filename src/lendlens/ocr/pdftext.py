"""Text-layer reader for born-digital PDFs (no OCR, no ML dependencies).

Useful as a fast path and for running the pipeline and tests without Docling
or PaddleOCR installed. Embedded text has no recognition error, so lines get
confidence 1.0; uncertainty then comes only from extraction and validation.
"""

from __future__ import annotations

from pathlib import Path

from .base import BackendUnavailable, OCRDocument, OCRLine


class PdfTextBackend:
    name = "pdftext"

    def read(self, path: Path) -> OCRDocument:
        if path.suffix.lower() != ".pdf":
            raise BackendUnavailable(f"pdftext only reads PDFs, got {path.name}; use docling or paddle")
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(path))
        lines: list[OCRLine] = []
        try:
            for page_no, page in enumerate(pdf, start=1):
                text = page.get_textpage().get_text_bounded()
                for raw in text.splitlines():
                    if raw.strip():
                        lines.append(OCRLine(text=raw.strip(), confidence=1.0, page=page_no))
            page_count = len(pdf)
        finally:
            pdf.close()
        if not lines:
            raise BackendUnavailable(f"{path.name} has no text layer (scanned?); use docling or paddle")
        return OCRDocument(lines=lines, backend=self.name, page_count=page_count)
