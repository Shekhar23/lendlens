import json
from decimal import Decimal
from pathlib import Path

import pytest

from lendlens.evaluate import evaluate
from lendlens.ocr.base import OCRDocument, OCRLine, group_boxes_into_lines
from lendlens.ocr.pdftext import PdfTextBackend
from lendlens.pipeline import extract, process_file
from lendlens.schemas import DocumentStatus, ExtractionResult, FieldStatus


def run(samples: Path, name: str) -> ExtractionResult:
    return process_file(samples / name, backend="pdftext")


@pytest.mark.parametrize(
    "name,doc_type",
    [
        ("pan_card.pdf", "pan_card"),
        ("aadhaar_card.pdf", "aadhaar_card"),
        ("salary_slip_2026_10.pdf", "salary_slip"),
        ("bank_statement_2026_q3.pdf", "bank_statement"),
    ],
)
def test_clean_documents_match_truth_and_auto_approve(samples, name, doc_type):
    result = run(samples, name)
    truth = json.loads((samples / "truth" / f"{Path(name).stem}.json").read_text())
    assert result.document.doc_type.value == doc_type
    dumped = result.document.model_dump(mode="json")
    for field, expected in truth["fields"].items():
        assert dumped[field]["value"] == expected, field
    assert result.status == DocumentStatus.AUTO_APPROVED
    # Output is valid strict JSON.
    ExtractionResult.model_validate_json(result.model_dump_json())


def test_tampered_salary_slip_goes_to_review(samples):
    result = run(samples, "salary_slip_2026_10_tampered.pdf")
    assert result.status == DocumentStatus.PENDING_REVIEW
    assert {"gross_earnings", "total_deductions", "net_pay"} <= set(result.fields_needing_review)
    assert result.document.net_pay.value == Decimal("97500.00")
    assert "net pay reads" in result.document.net_pay.issues[0]
    assert result.document.employee_name.status == FieldStatus.AUTO_ACCEPTED


def test_bad_aadhaar_checksum_goes_to_review_and_is_masked(samples):
    result = run(samples, "aadhaar_card_bad_checksum.pdf")
    f = result.document.aadhaar_number_masked
    assert result.fields_needing_review == ["aadhaar_number_masked"]
    assert f.value.startswith("XXXX XXXX ")
    assert "Verhoeff" in f.issues[0]
    # The full number never appears in the output.
    assert "23456789012" not in result.model_dump_json()


def test_low_ocr_confidence_routes_to_review(samples):
    """Same text, but as if a noisy OCR engine read the PAN line with 0.6 confidence."""
    ocr = PdfTextBackend().read(samples / "pan_card.pdf")
    for line in ocr.lines:
        if "ABCPE1234F" in line.text:
            line.confidence = 0.6
    result = extract(ocr, samples / "pan_card.pdf")
    assert result.fields_needing_review == ["pan"]
    assert result.document.pan.confidence == pytest.approx(0.6 * 0.95)
    assert result.document.pan.evidence.ocr_confidence == 0.6


def test_bank_rows_with_dropped_empty_cells(samples):
    """Table extractors often drop '-' cells; direction is inferred from the balance."""
    ocr = PdfTextBackend().read(samples / "bank_statement_2026_q3.pdf")
    for line in ocr.lines:
        line.text = line.text.replace(" - ", " ")
    result = extract(ocr, samples / "bank_statement_2026_q3.pdf")
    truth = json.loads((samples / "truth" / "bank_statement_2026_q3.json").read_text())
    assert result.document.model_dump(mode="json")["transactions"]["value"] == truth["fields"]["transactions"]
    assert result.status == DocumentStatus.AUTO_APPROVED


def test_bank_balance_break_is_flagged(samples):
    ocr = PdfTextBackend().read(samples / "bank_statement_2026_q3.pdf")
    row = next(line for line in ocr.lines if "UPI/RENT/LANDLORD" in line.text)
    row.text = row.text.replace("22,000.00", "2,000.00")  # an OCR misread
    result = extract(ocr, samples / "bank_statement_2026_q3.pdf")
    assert "transactions" in result.fields_needing_review
    assert any("does not follow" in i for i in result.document.transactions.issues)


def test_group_boxes_into_lines():
    boxes = [
        ("Name:", 0.99, (10, 100, 60, 120)),
        ("RAHUL", 0.80, (70, 102, 130, 121)),
        ("ESWARAN", 0.95, (140, 99, 220, 119)),
        ("DOB:", 0.97, (10, 140, 50, 160)),
    ]
    lines = group_boxes_into_lines(boxes, page=1)
    assert [line.text for line in lines] == ["Name:  RAHUL  ESWARAN", "DOB:"]
    assert lines[0].confidence == 0.80


def test_unknown_document_is_rejected(tmp_path):
    from lendlens.extractors import UnknownDocument, classify

    with pytest.raises(UnknownDocument):
        classify(OCRDocument(lines=[OCRLine("Lunch menu: idli, dosa", 1.0, 1)], backend="test", page_count=1))


def test_evaluate_on_samples(samples):
    report = evaluate(samples, backend="pdftext", threshold=0.85)
    assert report["files_failed"] == 0
    assert report["doc_type_accuracy"] == 1.0
    assert report["field_accuracy"] == 1.0
    assert report["auto_accept_precision"] == 1.0


def test_bank_name_cross_checked_against_ifsc(samples):
    """OCR can be confident and wrong; the IFSC prefix identifies the bank."""
    ocr = PdfTextBackend().read(samples / "bank_statement_2026_q3.pdf")
    for line in ocr.lines:
        line.text = line.text.replace("Synthetic Bank Ltd", "Synthetic B Bank Ltd").replace("Account Number", "AccountNumber")
    result = extract(ocr, samples / "bank_statement_2026_q3.pdf")
    assert result.fields_needing_review == ["bank_name"]
    assert "belongs to 'Synthetic Bank Ltd'" in result.document.bank_name.issues[0]
    assert result.document.account_number.value == "50100123456789"  # label found without its space
