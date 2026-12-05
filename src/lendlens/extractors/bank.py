"""Bank statement extraction, including the transaction table."""

from __future__ import annotations

import re
from decimal import Decimal

from ..ocr.base import OCRDocument, OCRLine
from ..schemas import BankStatement, Evidence, ExtractedField, Transaction
from ..validators import (
    AMOUNT_PATTERN,
    DATE_PATTERN,
    bank_for_ifsc,
    check_account_number,
    check_ifsc,
    check_person_name,
    parse_amount,
    parse_date,
)
from .common import Hit, build_field, clean_name, find_labeled, penalise
from .kyc import NAME_PATTERN

BANK_NAME_RE = re.compile(r"\b[A-Z][A-Za-z&. ]*\bBank\b(?: Ltd\.?| Limited)?")
ROW_RE = re.compile(rf"^({DATE_PATTERN})\s+(.*)$")
# Table amounts always carry paise, which keeps reference numbers in descriptions out.
CELL_RE = re.compile(r"\s+([0-9][0-9,]*\.[0-9]{2}|-)$")
RECONCILE_FAIL_FACTOR = 0.5
WEIGHT_HEADER = 0.9


def _bank_name_hit(ocr: OCRDocument) -> Hit | None:
    for line in ocr.lines[:8]:
        if m := BANK_NAME_RE.search(line.text):
            return Hit(m.group(0).strip(), line, WEIGHT_HEADER)
    return None


def _parse_rows(lines: list[OCRLine], opening: Decimal | None) -> tuple[list[Transaction], list[OCRLine], list[str]]:
    """Parse table rows. Rows look like: date, description, [debit], [credit], balance.

    Table extractors drop empty cells, so a row may carry only one amount plus
    the balance. Its direction is then inferred from the change in balance.
    """
    txns, used, issues = [], [], []
    prev = opening
    for line in lines:
        m = ROW_RE.match(line.text.replace("|", " ").strip())
        if not m:
            continue
        rest, cells = m.group(2), []
        while len(cells) < 3 and (c := CELL_RE.search(rest)):
            cells.insert(0, c.group(1))
            rest = rest[: c.start()]
        amounts = [None if c == "-" else parse_amount(c) for c in cells]
        if len(amounts) < 2 or amounts[-1] is None:
            continue

        balance = amounts[-1]
        if len(amounts) == 3:
            debit, credit = amounts[0], amounts[1]
        else:
            amt = amounts[0]
            if prev is not None and prev + amt == balance:
                debit, credit = None, amt
            else:
                debit, credit = amt, None
        row_no = len(txns) + 1
        if prev is not None and prev - (debit or 0) + (credit or 0) != balance:
            issues.append(f"row {row_no} ({m.group(1)}): balance {balance} does not follow from previous {prev}")
        txns.append(
            Transaction(
                date=parse_date(m.group(1)),
                description=" ".join(rest.split()),
                debit=debit,
                credit=credit,
                balance=balance,
            )
        )
        used.append(line)
        prev = balance
    return txns, used, issues


def extract_bank_statement(ocr: OCRDocument) -> BankStatement:
    lines = ocr.lines
    period_hit = find_labeled(
        lines, [r"Statement Period", r"Period", r"From"], rf"(?:{DATE_PATTERN})\s*(?:to|-)\s*(?:{DATE_PATTERN})"
    )
    period_dates = re.findall(DATE_PATTERN, period_hit.raw) if period_hit else []

    def period_part(i: int):
        if not period_hit:
            return None
        return Hit(period_dates[i], period_hit.line, period_hit.weight)

    stmt = BankStatement(
        bank_name=build_field(_bank_name_hit(ocr)),
        account_holder=build_field(
            find_labeled(lines, [r"Account Holder", r"Customer Name", r"^\s*Name\b"], NAME_PATTERN),
            clean_name,
            check_person_name,
        ),
        account_number=build_field(
            find_labeled(lines, [r"Account (?:Number|No\.?)", r"A/c (?:No\.?|Number)"], r"[0-9]{6,20}"),
            check=check_account_number,
        ),
        ifsc=build_field(find_labeled(lines, [r"IFSC(?: Code)?"], r"[A-Z0-9]{11}"), str.upper, check_ifsc),
        period_start=build_field(period_part(0), parse_date),
        period_end=build_field(period_part(1), parse_date),
        opening_balance=build_field(find_labeled(lines, [r"Opening Balance"], AMOUNT_PATTERN), parse_amount),
        closing_balance=build_field(find_labeled(lines, [r"Closing Balance"], AMOUNT_PATTERN), parse_amount),
        transactions=ExtractedField[list[Transaction]](value=None, confidence=0.0, issues=["no transaction rows found"]),
    )

    txns, used, issues = _parse_rows(lines, stmt.opening_balance.value)
    if txns:
        conf = min(line.confidence for line in used) * (RECONCILE_FAIL_FACTOR if issues else 1.0)
        stmt.transactions = ExtractedField[list[Transaction]](
            value=txns,
            confidence=round(conf, 4),
            evidence=Evidence(
                page=used[0].page,
                text=f"{len(txns)} rows; first: {used[0].text}",
                ocr_confidence=round(min(line.confidence for line in used), 4),
            ),
            issues=issues,
        )

    _cross_check(stmt)
    return stmt


def _cross_check(stmt: BankStatement) -> None:
    # OCR can be confidently wrong about a header ("Synthetic B Bank Ltd"); the IFSC pins the bank.
    if stmt.ifsc.value and stmt.bank_name.value and not stmt.ifsc.issues:
        expected = bank_for_ifsc(stmt.ifsc.value)
        if expected and expected.lower() != stmt.bank_name.value.lower():
            penalise(stmt.bank_name, f"IFSC {stmt.ifsc.value[:4]} belongs to '{expected}'")

    opening, closing, txns = stmt.opening_balance.value, stmt.closing_balance.value, stmt.transactions.value
    if opening is not None and closing is not None and txns:
        net = sum((t.credit or 0) - (t.debit or 0) for t in txns)
        if opening + net != closing:
            issue = f"opening {opening} + net movement {net} = {opening + net}, but closing reads {closing}"
            penalise(stmt.closing_balance, issue)
            penalise(stmt.opening_balance, issue)
    start, end = stmt.period_start.value, stmt.period_end.value
    if start and end:
        if start > end:
            penalise(stmt.period_start, "period start is after period end")
        elif txns and any(not (start <= t.date <= end) for t in txns):
            penalise(stmt.transactions, "some transactions fall outside the statement period")
