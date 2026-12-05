"""OCR backend selection."""

from __future__ import annotations

from pathlib import Path

from .base import BackendUnavailable, OCRBackend, OCRDocument, OCRLine

BACKENDS = ("auto", "docling", "paddle", "pdftext")

_cache: dict[str, OCRBackend] = {}


def get_backend(name: str) -> OCRBackend:
    """Return a (cached) backend instance. Model-loading backends are expensive to build."""
    if name not in _cache:
        if name == "docling":
            from .docling import DoclingBackend

            _cache[name] = DoclingBackend()
        elif name == "paddle":
            from .paddle import PaddleBackend

            _cache[name] = PaddleBackend()
        elif name == "pdftext":
            from .pdftext import PdfTextBackend

            _cache[name] = PdfTextBackend()
        else:
            raise ValueError(f"unknown OCR backend {name!r}; choose from {BACKENDS}")
    return _cache[name]


def read_document(path: Path, backend: str = "auto") -> OCRDocument:
    """OCR a file. ``auto`` tries Docling, then PaddleOCR, then the PDF text layer."""
    if backend != "auto":
        return get_backend(backend).read(path)
    errors = []
    for name in ("docling", "paddle", "pdftext"):
        try:
            return get_backend(name).read(path)
        except BackendUnavailable as e:
            errors.append(f"{name}: {e}")
    raise BackendUnavailable("no OCR backend could read the file:\n  " + "\n  ".join(errors))


__all__ = ["BACKENDS", "BackendUnavailable", "OCRDocument", "OCRLine", "get_backend", "read_document"]
