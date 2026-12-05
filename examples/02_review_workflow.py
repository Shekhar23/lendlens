"""Example 2: the human-in-the-loop flow, in code.

    python examples/02_review_workflow.py

Processes the tampered salary slip (net pay inflated from 70,500 to 97,500),
shows what lands in the review queue, then plays a reviewer who:
  1. approves gross earnings and total deductions as read,
  2. tries an invalid correction for net pay (rejected by validation),
  3. corrects net pay to 70500.00 with a note.
Writes the before/after JSON to examples/outputs/ and prints the audit trail.
"""

from __future__ import annotations

from pathlib import Path

from lendlens.pipeline import process_file
from lendlens.review_queue import ReviewError, ReviewQueue

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).parent / "outputs"
SLIP = ROOT / "samples" / "salary_slip_2026_10_tampered.pdf"


def main() -> None:
    OUT.mkdir(exist_ok=True)
    db = OUT / "example_review.db"
    db.unlink(missing_ok=True)
    queue = ReviewQueue(db)

    result = process_file(SLIP, backend="pdftext")
    (OUT / "salary_slip_tampered_before_review.json").write_text(result.model_dump_json(indent=2) + "\n")
    queued = queue.submit(result)
    print(f"{SLIP.name}: {result.status.value}, {queued} fields queued\n")

    items = {item.field: item for item in queue.items()}
    for item in items.values():
        print(f"  #{item.id} {item.field:18} conf={item.confidence:.2f} value={item.extracted}")
        print(f"     evidence: {item.evidence}")
        print(f"     issue:    {item.issues[0]}")

    print("\nreviewer approves gross_earnings and total_deductions")
    queue.approve(items["gross_earnings"].id, reviewer="asha")
    queue.approve(items["total_deductions"].id, reviewer="asha")

    print("reviewer tries to save 'seventy thousand' as net pay")
    try:
        queue.correct(items["net_pay"].id, "seventy thousand", reviewer="asha")
    except ReviewError as e:
        print(f"  rejected: {e}")

    print("reviewer corrects net_pay to 70500.00")
    final = queue.correct(
        items["net_pay"].id, "70500.00", reviewer="asha", note="gross - deductions; matches NEFT salary credit"
    )
    (OUT / "salary_slip_tampered_after_review.json").write_text(final.model_dump_json(indent=2) + "\n")

    print(f"\ndocument status: {final.status.value}")
    print(f"net_pay: {final.document.net_pay.value} ({final.document.net_pay.status.value})\n")
    print("audit trail:")
    for item in queue.items(status=None):
        print(
            f"  {item.field:18} {item.status:9} extracted={item.extracted} final={item.final}"
            f" by {item.reviewer} at {item.reviewed_at}" + (f"  note: {item.note}" if item.note else "")
        )


if __name__ == "__main__":
    main()
