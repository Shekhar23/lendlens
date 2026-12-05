"""Document classification and dispatch to per-type extractors."""

from __future__ import annotations

import re

from ..ocr.base import OCRDocument
from ..schemas import DocType
from .bank import extract_bank_statement
from .income import extract_salary_slip
from .kyc import extract_aadhaar_card, extract_pan_card

EXTRACTORS = {
    DocType.PAN_CARD: extract_pan_card,
    DocType.AADHAAR_CARD: extract_aadhaar_card,
    DocType.SALARY_SLIP: extract_salary_slip,
    DocType.BANK_STATEMENT: extract_bank_statement,
}

# Keyword evidence per document type; the highest total score wins.
_KEYWORDS: dict[DocType, list[tuple[str, int]]] = {
    DocType.PAN_CARD: [
        (r"permanent account number", 3),
        (r"income tax department", 3),
        (r"father'?s name", 1),
    ],
    DocType.AADHAAR_CARD: [
        (r"aadhaar", 3),
        (r"unique identification authority", 3),
        (r"\bvid\b", 1),
        (r"\bgender\b", 1),
    ],
    DocType.SALARY_SLIP: [
        (r"salary slip|pay ?slip", 3),
        (r"net pay|net salary|take home", 2),
        (r"gross earnings|total earnings", 2),
        (r"total deductions?", 2),
        (r"employee (?:id|code|name)", 1),
    ],
    DocType.BANK_STATEMENT: [
        (r"statement of account|account statement|bank statement", 3),
        (r"opening balance", 2),
        (r"closing balance", 2),
        (r"\bifsc\b", 1),
        (r"\bdebit\b.*\bcredit\b.*\bbalance\b", 2),
    ],
}


class UnknownDocument(ValueError):
    pass


def classify(ocr: OCRDocument) -> tuple[DocType, dict[DocType, int]]:
    text = ocr.text.lower()
    scores = {
        doc_type: sum(weight for pattern, weight in rules if re.search(pattern, text))
        for doc_type, rules in _KEYWORDS.items()
    }
    best = max(scores, key=scores.get)
    if scores[best] < 3:
        raise UnknownDocument(f"could not identify document type (scores: { {k.value: v for k, v in scores.items()} })")
    return best, scores
