"""Example 1: extract one document and inspect every field.

    python examples/01_extract_one_document.py samples/salary_slip_2026_10.pdf
    python examples/01_extract_one_document.py samples/pan_card_scan.png --backend docling

Prints a field table and writes the full ExtractionResult JSON to examples/outputs/.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from lendlens.pipeline import process_file

OUT = Path(__file__).parent / "outputs"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--backend", default="auto", choices=["auto", "docling", "paddle", "pdftext"])
    parser.add_argument("--threshold", type=float, default=0.85)
    args = parser.parse_args()

    result = process_file(args.file, backend=args.backend, threshold=args.threshold)

    print(f"file        {args.file.name}")
    print(f"doc type    {result.document.doc_type.value}")
    print(f"OCR         {result.ocr_backend}")
    print(f"status      {result.status.value}")
    print(f"overall     {result.overall_confidence:.3f}  (lowest field confidence)\n")
    print(f"{'field':24} {'conf':>6}  {'status':14} value")
    for name, field in result.fields().items():
        value = f"{len(field.value)} rows" if isinstance(field.value, list) else field.value
        print(f"{name:24} {field.confidence:6.3f}  {field.status.value:14} {value}")
        for issue in field.issues:
            print(f"{'':24} {'':6}  ! {issue}")

    OUT.mkdir(exist_ok=True)
    out = OUT / f"{args.file.stem}.json"
    out.write_text(result.model_dump_json(indent=2) + "\n")
    print(f"\nJSON written to {out}")


if __name__ == "__main__":
    main()
