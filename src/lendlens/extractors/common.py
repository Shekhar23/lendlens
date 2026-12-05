"""Shared extraction helpers and the confidence model.

Field confidence = OCR confidence of the source line
                 x extraction weight (how the value was located)
                 x validation factor (format and cross-document checks)

Each factor is in [0, 1], so a field can only be as trustworthy as the weakest
link: a perfectly read value found by a loose pattern, or a cleanly labelled
value that fails its checksum, both drop below the review threshold.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

from ..ocr.base import OCRLine
from ..schemas import Evidence, ExtractedField

# How the value was located.
WEIGHT_SAME_LINE = 1.0  # "Label: value" on one line
WEIGHT_NEXT_LINE = 0.95  # label on one line, value directly below (common in OCR output)
WEIGHT_PATTERN_ONLY = 0.7  # no label, matched by shape alone (e.g. a PAN-shaped token)

# Validation penalties.
FORMAT_FAIL_FACTOR = 0.5
CROSS_CHECK_FAIL_FACTOR = 0.6


@dataclass
class Hit:
    raw: str
    line: OCRLine
    weight: float


def find_labeled(
    lines: list[OCRLine], labels: list[str], value_pattern: str, *, next_line: bool = True
) -> Hit | None:
    """Find ``value_pattern`` after any of ``labels`` on the same line, or on the line below."""
    # OCR often drops the space inside labels ("AccountNumber:"), so spaces are optional.
    label_re = re.compile(r"(?:%s)\s*[:\-]?\s*" % "|".join(l.replace(" ", r"\s*") for l in labels), re.IGNORECASE)
    value_re = re.compile(value_pattern)
    for i, line in enumerate(lines):
        m = label_re.search(line.text)
        if not m:
            continue
        v = value_re.search(line.text[m.end():])
        if v:
            return Hit(v.group(0).strip(), line, WEIGHT_SAME_LINE)
        if next_line and i + 1 < len(lines) and lines[i + 1].page == line.page:
            below = lines[i + 1]
            v = value_re.match(below.text.strip())
            if v:
                return Hit(v.group(0).strip(), below, WEIGHT_NEXT_LINE)
    return None


def find_pattern(lines: list[OCRLine], pattern: str) -> Hit | None:
    value_re = re.compile(pattern)
    for line in lines:
        v = value_re.search(line.text)
        if v:
            return Hit(v.group(0).strip(), line, WEIGHT_PATTERN_ONLY)
    return None


def missing(issue: str = "not found in document") -> ExtractedField:
    return ExtractedField(value=None, confidence=0.0, issues=[issue])


def build_field(
    hit: Hit | None,
    parse: Callable[[str], Any] = lambda s: s,
    check: Callable[[Any], str | None] | None = None,
) -> ExtractedField:
    """Turn a hit into a scored ExtractedField (status is set later by the pipeline)."""
    if hit is None:
        return missing()
    value = parse(hit.raw)
    if value is None:
        return ExtractedField(
            value=None,
            confidence=0.0,
            evidence=_evidence(hit),
            issues=[f"could not parse '{hit.raw}'"],
        )
    issues = []
    factor = 1.0
    if check is not None and (issue := check(value)):
        issues.append(issue)
        factor = FORMAT_FAIL_FACTOR
    return ExtractedField(
        value=value,
        confidence=round(hit.line.confidence * hit.weight * factor, 4),
        evidence=_evidence(hit),
        issues=issues,
    )


def penalise(field: ExtractedField, issue: str, factor: float = CROSS_CHECK_FAIL_FACTOR) -> None:
    """Apply a cross-check failure to a field in place."""
    if field.value is None:
        return
    field.issues = [*field.issues, issue]
    field.confidence = round(field.confidence * factor, 4)


def _evidence(hit: Hit) -> Evidence:
    return Evidence(page=hit.line.page, text=hit.line.text, ocr_confidence=round(hit.line.confidence, 4))


def clean_name(raw: str) -> str:
    return re.sub(r"\s+", " ", raw).strip(" .:-").upper()
