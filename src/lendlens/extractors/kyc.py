"""PAN and Aadhaar card extraction."""

from __future__ import annotations

from ..ocr.base import OCRDocument
from ..schemas import AadhaarCard, ExtractedField, PanCard
from ..validators import (
    DATE_PATTERN,
    check_aadhaar,
    check_dob,
    check_pan,
    check_person_name,
    mask_aadhaar,
    parse_date,
)
from .common import build_field, clean_name, find_labeled, find_pattern, penalise

# Upper-case words separated by single spaces; the \b stops "ESWARAN Employee" at ESWARAN.
NAME_PATTERN = r"[A-Z][A-Z.']*\b(?: [A-Z][A-Z.']*\b)*"
PAN_PATTERN = r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"
# Loose on purpose: OCR often confuses O/0 and I/1, so let the checksum decide.
AADHAAR_PATTERN = r"\b[0-9OIl]{4}\s?[0-9OIl]{4}\s?[0-9OIl]{4}\b"


def _normalise_digits(raw: str) -> str:
    return raw.translate(str.maketrans("OIl", "011")).replace(" ", "")


def extract_pan_card(ocr: OCRDocument) -> PanCard:
    lines = ocr.lines
    pan_hit = find_labeled(lines, [r"Permanent Account Number"], PAN_PATTERN) or find_pattern(lines, PAN_PATTERN)
    name = build_field(find_labeled(lines, [r"^\s*Name\b"], NAME_PATTERN), clean_name, check_person_name)
    father = build_field(
        find_labeled(lines, [r"Father'?s Name"], NAME_PATTERN), clean_name, check_person_name
    )
    card = PanCard(
        pan=build_field(pan_hit, str.upper, check_pan),
        name=name,
        father_name=father,
        date_of_birth=build_field(
            find_labeled(lines, [r"Date of Birth", r"\bDOB\b"], DATE_PATTERN), parse_date, check_dob
        ),
    )
    # For individuals the 5th PAN character is the first letter of the surname.
    if card.pan.value and card.pan.value[3] == "P" and name.value:
        surname = name.value.split()[-1]
        if surname[0] != card.pan.value[4]:
            penalise(card.pan, f"5th character '{card.pan.value[4]}' does not match surname '{surname}'")
            penalise(name, "surname initial does not match PAN")
    return card


def extract_aadhaar_card(ocr: OCRDocument) -> AadhaarCard:
    lines = ocr.lines
    number_hit = find_labeled(lines, [r"Aadhaar (?:No|Number)\.?", r"VID"], AADHAAR_PATTERN) or find_pattern(
        lines, AADHAAR_PATTERN
    )
    number = build_field(number_hit, _normalise_digits, check_aadhaar)
    # Validate on the full number, then keep only the masked form.
    if number.value is not None:
        number = ExtractedField[str](
            value=mask_aadhaar(number.value),
            confidence=number.confidence,
            evidence=number.evidence.model_copy(update={"text": mask_aadhaar(number.value)}),
            issues=number.issues,
        )

    return AadhaarCard(
        aadhaar_number_masked=number,
        name=build_field(find_labeled(lines, [r"^\s*Name\b"], NAME_PATTERN), clean_name, check_person_name),
        date_of_birth=build_field(
            find_labeled(lines, [r"Date of Birth", r"\bDOB\b", r"Year of Birth"], DATE_PATTERN), parse_date, check_dob
        ),
        gender=build_field(
            find_labeled(lines, [r"Gender", r"Sex"], r"(?i)\b(?:FEMALE|MALE|TRANSGENDER)\b")
            or find_pattern(lines, r"(?i)\b(?:FEMALE|MALE|TRANSGENDER)\b"),
            str.upper,
        ),
        address=build_field(
            find_labeled(lines, [r"Address"], r".{10,}"),
            lambda s: " ".join(s.split()),
            lambda s: None if any(ch.isdigit() for ch in s[-8:]) else "address has no PIN code",
        ),
    )
