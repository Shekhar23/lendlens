"""Salary slip extraction."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal

from ..ocr.base import OCRDocument
from ..schemas import SalarySlip
from ..validators import AMOUNT_PATTERN, check_pan, check_pay_period, check_person_name, parse_amount
from .common import Hit, build_field, clean_name, find_labeled, penalise
from .kyc import NAME_PATTERN, PAN_PATTERN

MONTH_YEAR_PATTERN = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[ ,'-]+\d{4}"
COMPANY_RE = re.compile(r"\b(?:Pvt\.?|Private|Ltd\.?|Limited|LLP|Inc\.?)\s*$", re.IGNORECASE)
WEIGHT_HEADER = 0.9
TOLERANCE = Decimal("1.00")


def _parse_month_year(raw: str) -> str | None:
    raw = re.sub(r"[,'-]+", " ", raw)
    for fmt in ("%B %Y", "%b %Y"):
        try:
            return datetime.strptime(" ".join(raw.split()), fmt).strftime("%Y-%m")
        except ValueError:
            continue
    return None


def _employer_hit(ocr: OCRDocument) -> Hit | None:
    # The employer is the first heading on the slip that looks like a company name.
    for line in ocr.lines[:8]:
        if COMPANY_RE.search(line.text):
            return Hit(line.text.strip(), line, WEIGHT_HEADER)
    return None


def extract_salary_slip(ocr: OCRDocument) -> SalarySlip:
    lines = ocr.lines
    slip = SalarySlip(
        employer_name=build_field(_employer_hit(ocr), lambda s: " ".join(s.split())),
        employee_name=build_field(
            find_labeled(lines, [r"Employee Name", r"^\s*Name\b"], NAME_PATTERN), clean_name, check_person_name
        ),
        employee_id=build_field(
            find_labeled(lines, [r"Employee (?:ID|Code|No\.?)", r"Emp\.? ?(?:ID|Code)"], r"[A-Z0-9][A-Z0-9/-]{2,}")
        ),
        employee_pan=build_field(find_labeled(lines, [r"\bPAN\b"], PAN_PATTERN), str.upper, check_pan),
        pay_period=build_field(
            find_labeled(lines, [r"month of", r"Pay Period", r"Payslip for"], MONTH_YEAR_PATTERN),
            _parse_month_year,
            check_pay_period,
        ),
        gross_earnings=build_field(
            find_labeled(lines, [r"Gross Earnings", r"Gross Salary", r"Total Earnings"], AMOUNT_PATTERN), parse_amount
        ),
        total_deductions=build_field(find_labeled(lines, [r"Total Deductions?"], AMOUNT_PATTERN), parse_amount),
        net_pay=build_field(
            find_labeled(lines, [r"Net Pay(?:able)?", r"Net Salary", r"Take Home"], AMOUNT_PATTERN), parse_amount
        ),
    )

    gross, ded, net = slip.gross_earnings.value, slip.total_deductions.value, slip.net_pay.value
    if None not in (gross, ded, net) and abs(gross - ded - net) > TOLERANCE:
        issue = f"gross {gross} - deductions {ded} = {gross - ded}, but net pay reads {net}"
        for f in (slip.gross_earnings, slip.total_deductions, slip.net_pay):
            penalise(f, issue)
    return slip
