"""Synthetic sample documents with ground truth.

All people, numbers, employers and banks are invented, and every page carries
a "SYNTHETIC SAMPLE" banner. The set deliberately includes documents that
should be caught by review: a tampered salary slip whose net pay does not add
up, and an Aadhaar card whose number fails its checksum. ``--scans`` also
writes degraded PNG "phone photos" that need a real OCR backend.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from reportlab.lib.colors import HexColor, black
from reportlab.pdfgen import canvas

from .validators import mask_aadhaar, verhoeff_check_digit

BANNER = "SYNTHETIC SAMPLE - NOT A REAL DOCUMENT"
CARD = (360, 228)
A4 = (595, 842)


@dataclass
class Person:
    name: str
    father_name: str
    dob: date
    gender: str
    pan: str
    aadhaar: str
    address: str
    employee_id: str
    account_number: str


def _aadhaar(base11: str) -> str:
    return base11 + verhoeff_check_digit(base11)


def _fmt_amount(x: Decimal) -> str:
    """Indian digit grouping: 1,25,000.00."""
    whole, frac = f"{x:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail]) + "." + frac


def _banner(c: canvas.Canvas, width: float, height: float, size: int = 7) -> None:
    c.setFillColor(HexColor("#B00020"))
    c.setFont("Helvetica-Bold", size)
    c.drawCentredString(width / 2, height - size - 4, BANNER)
    c.setFillColor(black)


# --- KYC ---------------------------------------------------------------------


def pan_card(path: Path, p: Person) -> dict:
    c = canvas.Canvas(str(path), pagesize=CARD)
    w, h = CARD
    c.setFillColor(HexColor("#E8F0FA"))
    c.rect(0, 0, w, h, fill=1, stroke=0)
    _banner(c, w, h)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(16, h - 32, "INCOME TAX DEPARTMENT")
    c.drawRightString(w - 16, h - 32, "GOVT. OF INDIA")
    c.setFont("Helvetica", 8)
    c.drawString(16, h - 50, "Permanent Account Number Card")
    c.setFont("Helvetica-Bold", 13)
    c.drawString(16, h - 66, p.pan)
    rows = [("Name", p.name), ("Father's Name", p.father_name), ("Date of Birth", p.dob.strftime("%d/%m/%Y"))]
    y = h - 92
    for label, value in rows:
        c.setFont("Helvetica", 7)
        c.drawString(16, y, label)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(16, y - 12, value)
        y -= 32
    c.rect(w - 96, 40, 76, 92)  # photo placeholder
    c.setFont("Helvetica", 6)
    c.drawCentredString(w - 58, 84, "PHOTO")
    c.save()
    return {"pan": p.pan, "name": p.name, "father_name": p.father_name, "date_of_birth": p.dob.isoformat()}


def aadhaar_card(path: Path, p: Person, number: str | None = None) -> dict:
    number = number or p.aadhaar
    c = canvas.Canvas(str(path), pagesize=CARD)
    w, h = CARD
    c.setFillColor(HexColor("#FFF8EC"))
    c.rect(0, 0, w, h, fill=1, stroke=0)
    _banner(c, w, h)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(16, h - 30, "Government of India")
    c.setFont("Helvetica", 7)
    c.drawString(16, h - 42, "Unique Identification Authority of India")
    rows = [
        f"Name: {p.name}",
        f"DOB: {p.dob.strftime('%d/%m/%Y')}",
        f"Gender: {p.gender}",
        f"Address: {p.address}",
    ]
    c.setFont("Helvetica", 9)
    y = h - 68
    for row in rows:
        c.drawString(16, y, row)
        y -= 18
    c.setFont("Helvetica-Bold", 14)
    spaced = f"{number[:4]} {number[4:8]} {number[8:]}"
    c.drawCentredString(w / 2, 34, f"Aadhaar No: {spaced}")
    c.save()
    return {
        "aadhaar_number_masked": mask_aadhaar(number),
        "name": p.name,
        "date_of_birth": p.dob.isoformat(),
        "gender": p.gender,
        "address": p.address,
    }


# --- Income ------------------------------------------------------------------

EMPLOYER = "Acme Synthetic Technologies Pvt Ltd"


def salary_slip(path: Path, p: Person, month: date, net_override: Decimal | None = None) -> dict:
    earnings = [
        ("Basic", Decimal("40000.00")),
        ("House Rent Allowance", Decimal("20000.00")),
        ("Special Allowance", Decimal("25000.00")),
    ]
    deductions = [
        ("Provident Fund", Decimal("4800.00")),
        ("Professional Tax", Decimal("200.00")),
        ("Income Tax (TDS)", Decimal("9500.00")),
    ]
    gross = sum(v for _, v in earnings)
    total_ded = sum(v for _, v in deductions)
    net = net_override if net_override is not None else gross - total_ded

    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4
    _banner(c, w, h, 9)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(48, h - 60, EMPLOYER)
    c.setFont("Helvetica", 9)
    c.drawString(48, h - 76, "Plot 42, Synthetic Tech Park, Pune, Maharashtra - 411057")
    c.setFont("Helvetica-Bold", 12)
    c.drawString(48, h - 104, f"Salary Slip for the month of {month.strftime('%B %Y')}")

    c.setFont("Helvetica", 10)
    info = [
        (f"Employee Name: {p.name}", f"Employee ID: {p.employee_id}"),
        (f"PAN: {p.pan}", f"Bank A/c: {p.account_number}"),
        ("Designation: Senior Engineer", "Days Paid: 30"),
    ]
    y = h - 134
    for left, right in info:
        c.drawString(48, y, left)
        c.drawString(320, y, right)
        y -= 16

    y -= 12
    c.setFont("Helvetica-Bold", 10)
    c.drawString(48, y, "Earnings")
    c.drawRightString(270, y, "Amount")
    c.drawString(320, y, "Deductions")
    c.drawRightString(547, y, "Amount")
    c.line(48, y - 4, 547, y - 4)
    c.setFont("Helvetica", 10)
    for (e_name, e_amt), (d_name, d_amt) in zip(earnings, deductions):
        y -= 18
        c.drawString(48, y, e_name)
        c.drawRightString(270, y, _fmt_amount(e_amt))
        c.drawString(320, y, d_name)
        c.drawRightString(547, y, _fmt_amount(d_amt))
    y -= 24
    c.line(48, y + 12, 547, y + 12)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(48, y, f"Gross Earnings: {_fmt_amount(gross)}")
    c.drawString(320, y, f"Total Deductions: {_fmt_amount(total_ded)}")
    y -= 30
    c.setFont("Helvetica-Bold", 12)
    c.drawString(48, y, f"Net Pay: Rs. {_fmt_amount(net)}")
    c.setFont("Helvetica-Oblique", 8)
    c.drawString(48, y - 40, "This is a computer generated payslip and does not require a signature.")
    c.save()
    return {
        "employer_name": EMPLOYER,
        "employee_name": p.name,
        "employee_id": p.employee_id,
        "employee_pan": p.pan,
        "pay_period": month.strftime("%Y-%m"),
        "gross_earnings": str(gross),
        "total_deductions": str(total_ded),
        "net_pay": str(net),
    }


# --- Bank statement ----------------------------------------------------------

BANK = "Synthetic Bank Ltd"
IFSC = "SYNB0001234"


def _transactions(start: date, months: int, salary: Decimal, rng: random.Random):
    rows = []
    for m in range(months):
        first = (start.replace(day=1) + timedelta(days=32 * m)).replace(day=1)
        rows.append((first, f"NEFT SALARY {EMPLOYER.upper()[:24]}", None, salary))
        rows.append((first + timedelta(days=2), "SI LOAN EMI SYNTH FINANCE", Decimal("18500.00"), None))
        rows.append((first + timedelta(days=4), "UPI/RENT/LANDLORD", Decimal("22000.00"), None))
        for d in sorted(rng.sample(range(6, 27), 4)):
            amt = Decimal(rng.randrange(300, 6000)) + Decimal(rng.choice(["0.00", "0.50", "0.99"]))
            rows.append((first + timedelta(days=d), rng.choice(["UPI/GROCERY MART", "POS FUEL STATION", "UPI/PHARMACY", "ATM WDL"]), amt, None))
        if m == 1:
            rows.append((first + timedelta(days=15), "IMPS REFUND ONLINE STORE", None, Decimal("1299.00")))
    return sorted(rows, key=lambda r: r[0])


def bank_statement(path: Path, p: Person, start: date, months: int = 3, seed: int = 7) -> dict:
    rng = random.Random(seed)
    opening = Decimal("125000.00")
    rows = _transactions(start, months, Decimal("70500.00"), rng)
    end = (start.replace(day=1) + timedelta(days=32 * months)).replace(day=1) - timedelta(days=1)

    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4

    def header(page_no: int) -> float:
        _banner(c, w, h, 9)
        c.setFont("Helvetica-Bold", 16)
        c.drawString(40, h - 56, BANK)
        c.setFont("Helvetica", 9)
        c.drawRightString(w - 40, h - 56, f"Page {page_no}")
        if page_no > 1:
            return h - 90
        c.setFont("Helvetica-Bold", 12)
        c.drawString(40, h - 80, "Statement of Account")
        c.setFont("Helvetica", 10)
        meta = [
            f"Account Holder: {p.name}",
            f"Account Number: {p.account_number}",
            f"IFSC: {IFSC}",
            f"Statement Period: {start.strftime('%d/%m/%Y')} to {end.strftime('%d/%m/%Y')}",
            f"Opening Balance: {_fmt_amount(opening)}",
        ]
        y = h - 102
        for line in meta:
            c.drawString(40, y, line)
            y -= 15
        return y - 10

    def table_header(y: float) -> float:
        c.setFont("Helvetica-Bold", 9)
        c.drawString(40, y, "Date")
        c.drawString(110, y, "Description")
        c.drawRightString(390, y, "Debit")
        c.drawRightString(470, y, "Credit")
        c.drawRightString(555, y, "Balance")
        c.line(40, y - 4, 555, y - 4)
        c.setFont("Helvetica", 9)
        return y - 18

    page_no = 1
    y = table_header(header(page_no))
    balance = opening
    txns = []
    for d, desc, debit, credit in rows:
        if y < 60:
            c.showPage()
            page_no += 1
            y = table_header(header(page_no))
        balance = balance - (debit or 0) + (credit or 0)
        c.drawString(40, y, d.strftime("%d/%m/%Y"))
        c.drawString(110, y, desc)
        c.drawRightString(390, y, _fmt_amount(debit) if debit else "-")
        c.drawRightString(470, y, _fmt_amount(credit) if credit else "-")
        c.drawRightString(555, y, _fmt_amount(balance))
        txns.append(
            {
                "date": d.isoformat(),
                "description": desc,
                "debit": str(debit) if debit else None,
                "credit": str(credit) if credit else None,
                "balance": str(balance),
            }
        )
        y -= 15
    y -= 10
    c.setFont("Helvetica-Bold", 10)
    c.drawString(40, y, f"Closing Balance: {_fmt_amount(balance)}")
    c.save()
    return {
        "bank_name": BANK,
        "account_holder": p.name,
        "account_number": p.account_number,
        "ifsc": IFSC,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "opening_balance": str(opening),
        "closing_balance": str(balance),
        "transactions": txns,
    }


# --- scans -------------------------------------------------------------------


def degrade_to_scan(pdf_path: Path, out_path: Path, seed: int = 0) -> None:
    """Render page 1 like a phone photo: slight rotation, blur, noise, JPEG artefacts."""
    import io

    import pypdfium2 as pdfium
    from PIL import Image, ImageFilter

    rng = random.Random(seed)
    pdf = pdfium.PdfDocument(str(pdf_path))
    img = pdf[0].render(scale=2.5).to_pil().convert("L")
    pdf.close()
    img = img.rotate(rng.uniform(-1.5, 1.5), expand=True, fillcolor=235)
    img = img.filter(ImageFilter.GaussianBlur(0.9))
    noise = Image.effect_noise(img.size, 18).convert("L")
    img = Image.blend(img, noise, 0.08)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=55)
    Image.open(buf).save(out_path)


# --- entry point -------------------------------------------------------------


def applicant() -> Person:
    return Person(
        name="RAHUL ESWARAN",
        father_name="KRISHNA ESWARAN",
        dob=date(1990, 3, 14),
        gender="MALE",
        pan="ABCPE1234F",
        aadhaar=_aadhaar("23456789012"),
        address="12 Lake View Road, Indiranagar, Bengaluru, Karnataka - 560038",
        employee_id="EMP-04217",
        account_number="50100123456789",
    )


def generate(out_dir: Path, scans: bool = True) -> list[Path]:
    """Write sample documents to ``out_dir`` and their ground truth to ``out_dir/truth``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    truth_dir = out_dir / "truth"
    truth_dir.mkdir(exist_ok=True)
    p = applicant()

    bad_aadhaar = p.aadhaar[:-1] + str((int(p.aadhaar[-1]) + 1) % 10)
    docs: list[tuple[str, str, object]] = [
        ("pan_card.pdf", "pan_card", lambda f: pan_card(f, p)),
        ("aadhaar_card.pdf", "aadhaar_card", lambda f: aadhaar_card(f, p)),
        ("aadhaar_card_bad_checksum.pdf", "aadhaar_card", lambda f: aadhaar_card(f, p, bad_aadhaar)),
        ("salary_slip_2026_08.pdf", "salary_slip", lambda f: salary_slip(f, p, date(2026, 8, 1))),
        ("salary_slip_2026_09.pdf", "salary_slip", lambda f: salary_slip(f, p, date(2026, 9, 1))),
        ("salary_slip_2026_10.pdf", "salary_slip", lambda f: salary_slip(f, p, date(2026, 10, 1))),
        (
            "salary_slip_2026_10_tampered.pdf",
            "salary_slip",
            lambda f: salary_slip(f, p, date(2026, 10, 1), net_override=Decimal("97500.00")),
        ),
        ("bank_statement_2026_q3.pdf", "bank_statement", lambda f: bank_statement(f, p, date(2026, 8, 1))),
    ]
    written = []
    for filename, doc_type, make in docs:
        path = out_dir / filename
        fields = make(path)
        (truth_dir / f"{path.stem}.json").write_text(
            json.dumps({"doc_type": doc_type, "fields": fields}, indent=2) + "\n"
        )
        written.append(path)

    if scans:
        for i, name in enumerate(["pan_card", "aadhaar_card", "salary_slip_2026_10", "bank_statement_2026_q3"]):
            scan = out_dir / f"{name}_scan.png"
            degrade_to_scan(out_dir / f"{name}.pdf", scan, seed=i)
            (truth_dir / f"{scan.stem}.json").write_text((truth_dir / f"{name}.json").read_text())
            written.append(scan)
    return written
