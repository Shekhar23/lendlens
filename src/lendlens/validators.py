"""Format checks and parsers for Indian lending documents.

Each ``check_*`` function returns ``None`` when the value is valid, or a short
human-readable issue string. The extractors use these to lower confidence, and
the review queue uses them to reject bad corrections.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
# 4th character of a PAN encodes the holder type (P = individual, C = company, ...).
PAN_HOLDER_TYPES = set("PCHFATBLJG")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
AADHAAR_RE = re.compile(r"^[2-9][0-9]{11}$")

# Verhoeff tables (used by UIDAI for the Aadhaar check digit).
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def verhoeff_valid(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def verhoeff_check_digit(number: str) -> str:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return str(_INV[c])


def check_pan(value: str) -> str | None:
    if not PAN_RE.match(value):
        return "PAN must be 5 letters, 4 digits, 1 letter (e.g. ABCPE1234F)"
    if value[3] not in PAN_HOLDER_TYPES:
        return f"PAN 4th character '{value[3]}' is not a valid holder type"
    return None


def check_aadhaar(value: str) -> str | None:
    digits = value.replace(" ", "")
    if not AADHAAR_RE.match(digits):
        return "Aadhaar must be 12 digits and cannot start with 0 or 1"
    if not verhoeff_valid(digits):
        return "Aadhaar checksum (Verhoeff) failed"
    return None


def check_ifsc(value: str) -> str | None:
    if not IFSC_RE.match(value):
        return "IFSC must be 4 letters, '0', then 6 alphanumerics (e.g. SYNB0001234)"
    return None


# The first four letters of an IFSC identify the bank. Production would load the
# full RBI IFSC master; the synthetic samples only need their own bank.
IFSC_BANKS = {
    "SYNB": "Synthetic Bank Ltd",
}


def bank_for_ifsc(ifsc: str) -> str | None:
    return IFSC_BANKS.get(ifsc[:4])


def check_account_number(value: str) -> str | None:
    if not re.fullmatch(r"[0-9]{9,18}", value):
        return "Account number must be 9-18 digits"
    return None


def check_person_name(value: str) -> str | None:
    if not re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,79}", value):
        return "Name contains unexpected characters"
    if len(value.split()) < 2:
        return "Name has a single word; expected first and last name"
    return None


def check_pay_period(value: str) -> str | None:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
        return "Pay period must be YYYY-MM"
    return None


def check_dob(value: date) -> str | None:
    today = date.today()
    age = today.year - value.year - ((today.month, today.day) < (value.month, value.day))
    if not 18 <= age <= 100:
        return f"Implied age {age} is outside 18-100"
    return None


def mask_aadhaar(value: str) -> str:
    """Only the last 4 digits of an Aadhaar number may be stored."""
    digits = value.replace(" ", "")
    return f"XXXX XXXX {digits[-4:]}"


# Field name -> format check. Used for extraction scoring and for reviewer corrections.
FORMAT_CHECKS = {
    "pan": check_pan,
    "employee_pan": check_pan,
    "ifsc": check_ifsc,
    "account_number": check_account_number,
    "name": check_person_name,
    "father_name": check_person_name,
    "employee_name": check_person_name,
    "account_holder": check_person_name,
    "pay_period": check_pay_period,
    "date_of_birth": check_dob,
}


# --- parsers -----------------------------------------------------------------

AMOUNT_PATTERN = r"(?:Rs\.?|INR|₹)?\s*[0-9][0-9,]*(?:\.[0-9]{1,2})?"
DATE_PATTERN = (
    r"\d{1,2}[/-]\d{1,2}[/-]\d{4}"
    r"|\d{1,2}[ -](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[ -]\d{4}"
    r"|\d{4}-\d{2}-\d{2}"
)
_DATE_FORMATS = ["%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y", "%Y-%m-%d"]


def parse_amount(text: str) -> Decimal | None:
    cleaned = re.sub(r"(?i)rs\.?|inr|₹|,|\s", "", text)
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def parse_date(text: str) -> date | None:
    text = text.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None
