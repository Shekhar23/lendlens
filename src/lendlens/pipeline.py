"""OCR -> classify -> extract -> score -> route to auto-approve or human review."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from .extractors import EXTRACTORS, classify
from .ocr import OCRDocument, read_document
from .schemas import DocType, DocumentStatus, ExtractionResult, FieldStatus

DEFAULT_THRESHOLD = 0.85


def document_id(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def extract(
    ocr: OCRDocument,
    source: Path,
    threshold: float = DEFAULT_THRESHOLD,
    doc_type: DocType | None = None,
) -> ExtractionResult:
    if doc_type is None:
        doc_type, _ = classify(ocr)
    document = EXTRACTORS[doc_type](ocr)

    needs_review = []
    for name in type(document).model_fields:
        if name == "doc_type":
            continue
        field = getattr(document, name)
        # Any open issue forces review, even if the score is high.
        if field.confidence >= threshold and not field.issues:
            field.status = FieldStatus.AUTO_ACCEPTED
        else:
            field.status = FieldStatus.NEEDS_REVIEW
            needs_review.append(name)

    confidences = [getattr(document, n).confidence for n in type(document).model_fields if n != "doc_type"]
    return ExtractionResult(
        document_id=document_id(source),
        source_file=str(source),
        ocr_backend=ocr.backend,
        page_count=ocr.page_count,
        review_threshold=threshold,
        document=document,
        overall_confidence=round(min(confidences), 4),
        fields_needing_review=needs_review,
        status=DocumentStatus.PENDING_REVIEW if needs_review else DocumentStatus.AUTO_APPROVED,
        processed_at=datetime.now(timezone.utc),
    )


def process_file(
    path: Path,
    backend: str = "auto",
    threshold: float = DEFAULT_THRESHOLD,
    doc_type: DocType | None = None,
) -> ExtractionResult:
    return extract(read_document(path, backend), path, threshold, doc_type)
