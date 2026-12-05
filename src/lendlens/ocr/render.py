"""Rasterise documents to page images (for OCR engines and the review UI)."""

from __future__ import annotations

from pathlib import Path

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def render_pages(path: Path, out_dir: Path, scale: float = 2.0) -> list[Path]:
    """Write one PNG per page into ``out_dir`` and return their paths."""
    if path.suffix.lower() in IMAGE_SUFFIXES:
        return [path]
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    try:
        outputs = []
        for i, page in enumerate(pdf, start=1):
            out = out_dir / f"{path.stem}_p{i}.png"
            page.render(scale=scale).to_pil().save(out)
            outputs.append(out)
        return outputs
    finally:
        pdf.close()


def render_page_png(path: Path, page: int, scale: float = 1.5) -> bytes:
    """Return a single page as PNG bytes."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    if path.suffix.lower() in IMAGE_SUFFIXES:
        Image.open(path).save(buf, format="PNG")
        return buf.getvalue()
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    try:
        pdf[page - 1].render(scale=scale).to_pil().save(buf, format="PNG")
    finally:
        pdf.close()
    return buf.getvalue()
