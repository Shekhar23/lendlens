from datetime import date

import pytest
from fastapi.testclient import TestClient

from lendlens.pipeline import process_file
from lendlens.review_queue import ReviewError, ReviewQueue
from lendlens.schemas import DocumentStatus, FieldStatus
from lendlens.web import create_app


@pytest.fixture
def queue(tmp_path):
    return ReviewQueue(tmp_path / "q.db")


def test_submit_enqueues_only_flagged_fields(queue, samples):
    assert queue.submit(process_file(samples / "pan_card.pdf", backend="pdftext")) == 0
    assert queue.submit(process_file(samples / "salary_slip_2026_10_tampered.pdf", backend="pdftext")) == 3
    items = queue.items()
    assert {i.field for i in items} == {"gross_earnings", "total_deductions", "net_pay"}
    # Resubmitting the same file does not duplicate items.
    queue.submit(process_file(samples / "salary_slip_2026_10_tampered.pdf", backend="pdftext"))
    assert len(queue.items()) == 3


def test_review_flow_completes_document(queue, samples):
    result = process_file(samples / "salary_slip_2026_10_tampered.pdf", backend="pdftext")
    queue.submit(result)
    items = {i.field: i for i in queue.items()}

    queue.approve(items["gross_earnings"].id, "asha")
    queue.approve(items["total_deductions"].id, "asha")
    with pytest.raises(ReviewError):
        queue.correct(items["net_pay"].id, "seventy thousand", "asha")
    final = queue.correct(items["net_pay"].id, "70500.00", "asha", note="matches bank credit")

    assert final.status == DocumentStatus.REVIEWED
    assert str(final.document.net_pay.value) == "70500.00"
    assert final.document.net_pay.status == FieldStatus.HUMAN_CORRECTED
    assert final.document.gross_earnings.status == FieldStatus.HUMAN_VERIFIED
    assert final.overall_confidence == pytest.approx(0.9)  # employer name, auto-accepted at 0.9
    assert queue.result(result.document_id) == final

    with pytest.raises(ReviewError):
        queue.approve(items["net_pay"].id, "asha")  # already resolved
    audit = {i.field: i for i in queue.items(status=None)}
    assert audit["net_pay"].extracted == "97500.00" and audit["net_pay"].final == "70500.00"
    assert audit["net_pay"].note == "matches bank credit"


def test_corrections_are_format_checked(queue, samples):
    queue.submit(process_file(samples / "aadhaar_card_bad_checksum.pdf", backend="pdftext"))
    (item,) = queue.items()
    with pytest.raises(ReviewError, match="checksum"):
        queue.correct(item.id, "2345 6789 0125", "asha")
    from lendlens.synth import applicant

    real = applicant().aadhaar
    result = queue.correct(item.id, real, "asha")
    assert result.document.aadhaar_number_masked.value == f"XXXX XXXX {real[-4:]}"
    assert real not in result.model_dump_json()


def test_date_correction_is_parsed(queue, samples):
    ocr_result = process_file(samples / "pan_card.pdf", backend="pdftext", threshold=0.99)
    queue.submit(ocr_result)
    dob = next(i for i in queue.items() if i.field == "date_of_birth")
    with pytest.raises(ReviewError):
        queue.correct(dob.id, "2020-01-01", "asha")  # implied age under 18
    result = queue.correct(dob.id, "1990-03-14", "asha")
    assert result.document.date_of_birth.value == date(1990, 3, 14)


def test_web_ui_and_api(tmp_path, samples):
    app = create_app(tmp_path / "w.db", backend="pdftext", upload_dir=tmp_path / "up")
    client = TestClient(app)
    with open(samples / "salary_slip_2026_10_tampered.pdf", "rb") as f:
        r = client.post("/upload", files={"file": ("slip.pdf", f, "application/pdf")}, follow_redirects=False)
    assert r.status_code == 303
    doc_url = r.headers["location"]
    doc_id = doc_url.rsplit("/", 1)[-1]

    page = client.get(doc_url)
    assert page.status_code == 200 and "net pay reads" in page.text
    assert client.get(f"{doc_url}/page/1.png").headers["content-type"] == "image/png"

    queue = client.get("/api/queue").json()
    assert len(queue) == 3
    bad = client.post(f"/api/review/{queue[0]['id']}", json={"reviewer": "asha", "action": "correct", "value": "abc"})
    assert bad.status_code == 422
    for item in queue:
        r = client.post(f"/review/{item['id']}", data={"action": "approve", "reviewer": "asha"}, follow_redirects=False)
        assert r.status_code == 303 and "error" not in r.headers["location"]
    assert client.get(f"/api/documents/{doc_id}").json()["status"] == "reviewed"
    assert "reviewed" in client.get("/").text
