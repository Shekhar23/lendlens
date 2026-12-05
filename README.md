# LendLens

**Loan document intelligence.**
Reads **KYC documents** (PAN, Aadhaar), **salary slips** and **bank statements** with Docling or
PaddleOCR, extracts their fields into **strict JSON validated by Pydantic** with a **confidence
score on every field**, and sends low-confidence fields to a **review queue** where a person
checks them.

Covers: document intelligence · structured outputs · human-in-the-loop (HITL) · lending.
All sample documents are synthetic.

![Review page](docs/images/02-review-tampered-slip.png)

---

## Contents

- [What it does](#what-it-does)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Document types and fields](#document-types-and-fields)
- [Confidence model](#confidence-model)
- [Validation and cross-checks](#validation-and-cross-checks)
- [Output JSON](#output-json)
- [Human review](#human-review)
- [OCR backends](#ocr-backends)
- [Synthetic samples](#synthetic-samples)
- [Evaluation and results](#evaluation-and-results)
- [Command reference](#command-reference)
- [Examples](#examples)
- [Tests](#tests)
- [Project layout](#project-layout)
- [Privacy and security](#privacy-and-security)
- [Limitations and next steps](#limitations-and-next-steps)

---

## What it does

| capability | details |
|---|---|
| Reads documents | PDFs (digital or scanned) and photos/scans (PNG, JPG, TIFF, BMP, WEBP) |
| OCR | **Docling** (default), **PaddleOCR**, or the PDF text layer (no ML needed) |
| Classifies | PAN card, Aadhaar card, salary slip, bank statement; unknown documents are rejected |
| Extracts | 26 fields across the 4 document types, including the full transaction table |
| Structured output | strict Pydantic models: no unknown keys, no silent type coercion, bounded confidences |
| Confidence | per field = OCR confidence × how the value was found × validation result |
| Validates | PAN format, Aadhaar Verhoeff checksum, IFSC, names, age from DOB, pay period |
| Cross-checks | net = gross − deductions; every bank balance row; opening + movement = closing; bank name vs IFSC; PAN vs surname; transactions inside the statement period |
| Routes | auto-accept at confidence ≥ 0.85 with no issues; everything else goes to review |
| Human review | web UI with the source page beside the fields, plus a CLI and a JSON API |
| Safe corrections | reviewer input is parsed into the field's type and run through the same checks |
| Audit trail | extracted value, final value, reviewer, note and time for every decision |
| Privacy | Aadhaar is checksum-validated then stored masked: `XXXX XXXX 1234` |
| Synthetic data | generator for clean, tampered, faulty and phone-photo documents, with an answer key |
| Evaluation | accuracy, review rate, auto-accept precision, and the share of errors caught by review |

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"              # core: reads digital PDFs from the PDF text layer
pip install -e ".[docling]"          # OCR for scans and photos (installs PyTorch, ~1 GB)
# or: pip install -e ".[paddle]"     # PaddleOCR instead

lendlens samples                     # synthetic PDFs, phone-photo scans, and samples/truth/*.json
lendlens process samples/            # OCR + extract + queue low-confidence fields
lendlens queue                       # what needs a person
lendlens serve                       # review UI at http://127.0.0.1:8000
lendlens eval samples --backend docling
pytest
```

Requires Python 3.10+. Docling downloads its layout and OCR models on first use.

## How it works

```
 file (PDF / photo)
   │
   ▼
 1. OCR          docling | paddle | pdftext       → lines of text, each with confidence, page, bbox
   │
   ▼
 2. Classify     keyword scoring                   → pan_card | aadhaar_card | salary_slip | bank_statement
   │
   ▼
 3. Extract      label rules per document type     → ExtractedField(value, confidence, evidence, issues)
   │             format checks + cross-checks lower the confidence and record issues
   ▼
 4. Route        confidence ≥ threshold, no issues → auto_accepted
   │             otherwise                         → needs_review → SQLite review queue
   ▼
 5. Review       web UI / CLI / API                → human_verified | human_corrected
                 document becomes "reviewed" when its last flagged field is resolved
```

1. **OCR** (`ocr/`). Every backend returns the same `OCRDocument`: a list of lines, each with
   text, a 0–1 confidence, a page number and a bounding box. Everything downstream is backend-neutral.
2. **Classify** (`extractors/__init__.py`). Weighted keyword rules score each document type
   ("Permanent Account Number", "Unique Identification Authority", "Net Pay", "Opening Balance",
   ...). Below a minimum score the file is rejected as `UnknownDocument` instead of being forced into a type.
3. **Extract** (`extractors/kyc.py`, `income.py`, `bank.py`). Each field is found by its label,
   either on the same line (`Net Pay: Rs. 70,500.00`) or on the line below (PAN cards print the
   label above the value). OCR quirks are handled: labels match without their spaces
   (`AccountNumber:`), and O/I/l are read as digits in Aadhaar numbers. Bank rows are parsed
   from the right (balance, credit, debit), and when a table extractor drops an empty cell the
   debit/credit direction comes from the change in balance.
4. **Route** (`pipeline.py`). See [Confidence model](#confidence-model).
5. **Review** (`review_queue.py`, `web.py`). See [Human review](#human-review).

## Document types and fields

Every field below is an `ExtractedField` carrying `value`, `confidence`, `status`, `evidence` and `issues`.

**PAN card** (`pan_card`)

| field | type | checks |
|---|---|---|
| `pan` | str | format `AAAAA9999A`; 4th letter a valid holder type; 5th letter = surname initial for individuals |
| `name` | str | letters, at least two words |
| `father_name` | str | letters, at least two words |
| `date_of_birth` | date | implied age 18–100 |

**Aadhaar card** (`aadhaar_card`)

| field | type | checks |
|---|---|---|
| `aadhaar_number_masked` | str | 12 digits, not starting 0/1, Verhoeff checksum; stored masked |
| `name` | str | letters, at least two words |
| `date_of_birth` | date | implied age 18–100 |
| `gender` | `MALE` \| `FEMALE` \| `TRANSGENDER` | enum |
| `address` | str | must end with a PIN code |

**Salary slip** (`salary_slip`)

| field | type | checks |
|---|---|---|
| `employer_name` | str | company-style heading (Pvt / Ltd / LLP / Inc) |
| `employee_name` | str | letters, at least two words |
| `employee_id` | str | |
| `employee_pan` | str | PAN format |
| `pay_period` | str `YYYY-MM` | from "for the month of October 2026" |
| `gross_earnings` | Decimal | gross − deductions = net |
| `total_deductions` | Decimal | gross − deductions = net |
| `net_pay` | Decimal | gross − deductions = net |

**Bank statement** (`bank_statement`)

| field | type | checks |
|---|---|---|
| `bank_name` | str | must match the bank encoded in the IFSC |
| `account_holder` | str | letters, at least two words |
| `account_number` | str | 9–18 digits |
| `ifsc` | str | format `AAAA0XXXXXX` |
| `period_start`, `period_end` | date | start ≤ end; transactions inside the period |
| `opening_balance`, `closing_balance` | Decimal | opening + credits − debits = closing |
| `transactions` | list of `{date, description, debit, credit, balance}` | every row's balance follows from the previous one |

## Confidence model

Each field's confidence is the product of three factors, each between 0 and 1, so a field is
only as trustworthy as its weakest part:

```
confidence = OCR confidence  ×  location weight  ×  validation factor
```

| factor | values |
|---|---|
| **OCR confidence** of the source line | Docling: the lowest OCR cell score under the text item, else the page `ocr_score`; PaddleOCR: the lowest box score on the line; PDF text layer: 1.0 |
| **Location weight** (how the value was found) | 1.0 label and value on the same line · 0.95 value on the line below its label · 0.9 document heading (employer, bank name) · 0.7 matched by shape only, no label |
| **Validation factor** | 1.0 passes · ×0.5 fails a format check (e.g. Aadhaar checksum) · ×0.6 fails a cross-check (e.g. net ≠ gross − deductions) · ×0.5 for a transaction table whose balances don't reconcile |

**Routing rule:** a field is `auto_accepted` only when its confidence is at least the threshold
(default **0.85**, set with `--threshold`) **and** it has no open issues. Any issue sends it to
review, however high the score. The document's `overall_confidence` is its lowest field confidence.

The cross-checks matter because OCR can be confidently wrong: on the bank statement scan, OCR read
"Synthetic **B** Bank Ltd" with 0.998 confidence. Only the IFSC-to-bank cross-check caught it.

## Validation and cross-checks

Implemented in `validators.py` and the extractors:

| check | where | effect |
|---|---|---|
| PAN format and holder type | PAN card, salary slip | ×0.5 + issue |
| PAN 5th letter = surname initial (individuals) | PAN card | ×0.6 on PAN and name |
| Aadhaar Verhoeff checksum | Aadhaar | ×0.5 + issue |
| IFSC format | bank statement | ×0.5 + issue |
| IFSC prefix → bank name | bank statement | ×0.6 on bank name |
| Account number 9–18 digits | bank statement | ×0.5 + issue |
| Names: letters, two or more words | all | ×0.5 + issue |
| Date of birth implies age 18–100 | KYC | ×0.5 + issue |
| Address ends with a PIN code | Aadhaar | ×0.5 + issue |
| Gross − deductions = net (±1.00) | salary slip | ×0.6 on all three amounts |
| Each row: previous balance − debit + credit = balance | bank statement | ×0.5 on transactions |
| Opening + net movement = closing | bank statement | ×0.6 on both balances |
| Period start ≤ end; transactions inside the period | bank statement | ×0.6 |

Parsers handle Indian formats: `Rs.` / `INR` / `₹`, lakh grouping (`1,25,000.00`), and day-first
dates (`14/03/1990`, `14-03-1990`, `14 Mar 1990`, `1990-03-14`).

## Output JSON

`ExtractionResult` (`schemas.py`) wraps one document:

```json
{
  "document_id": "322c89a4c8e573f6",
  "source_file": "samples/salary_slip_2026_10_tampered.pdf",
  "ocr_backend": "docling",
  "page_count": 1,
  "review_threshold": 0.85,
  "document": {
    "doc_type": "salary_slip",
    "employee_name": {
      "value": "RAHUL ESWARAN", "confidence": 1.0, "status": "auto_accepted",
      "evidence": {"page": 1, "text": "Employee Name: RAHUL ESWARAN", "ocr_confidence": 1.0},
      "issues": []
    },
    "net_pay": {
      "value": "97500.00", "confidence": 0.6, "status": "needs_review",
      "evidence": {"page": 1, "text": "Net Pay: Rs. 97,500.00", "ocr_confidence": 1.0},
      "issues": ["gross 85000.00 - deductions 14500.00 = 70500.00, but net pay reads 97500.00"]
    }
  },
  "overall_confidence": 0.6,
  "fields_needing_review": ["gross_earnings", "total_deductions", "net_pay"],
  "status": "pending_review",
  "processed_at": "2026-12-05T12:38:53Z"
}
```

(Some fields omitted. Full files are in [`examples/outputs/`](examples/outputs/).)

How the schema keeps the output strict:

- `extra="forbid"`: unknown keys are rejected.
- `strict=True`: no silent coercion (a string is not accepted as a date in Python input).
- `confidence` must be in [0, 1], and a missing value (`null`) must have confidence 0.
- `document` is a union of the four models, selected by `doc_type`.
- Money is `Decimal`, serialised as a string so no precision is lost.
- Every result written or stored is re-validated through the schema.

| field status | meaning |
|---|---|
| `auto_accepted` | at or above the threshold with no issues |
| `needs_review` | waiting for a reviewer |
| `human_verified` | a reviewer approved the extracted value |
| `human_corrected` | a reviewer replaced the value |

| document status | meaning |
|---|---|
| `auto_approved` | no field needed review |
| `pending_review` | at least one field is waiting for a reviewer |
| `reviewed` | every flagged field has been resolved |

## Human review

Low-confidence fields become rows in a SQLite review queue (`data/lendlens.db` by default),
ordered lowest confidence first. A reviewer can work in three places:

- **Web UI** (`lendlens serve`): the source page beside the fields; flagged rows show the OCR
  line the value came from and why it was flagged; approve or correct inline; upload new files.
  **Full guide with screenshots: [docs/web-ui.md](docs/web-ui.md).**
- **CLI**: `lendlens queue`, then `lendlens review <id> --reviewer asha` to approve or
  `--set <value>` to correct.
- **JSON API**: `GET /api/queue`, `GET /api/documents/{id}`, `POST /api/review/{item_id}`.

What happens on a decision:

1. A **correction** is parsed into the field's declared type (date, Decimal, enum, list of
   transactions) and run through the same format checks used at extraction. If it fails, it is
   rejected with the reason and the item stays open. A reviewer can't save an invalid PAN, a
   date of birth implying age 6, or an Aadhaar number with a bad checksum.
2. For Aadhaar, the reviewer types the full number from the card; it is checked and then stored masked.
3. The field's confidence becomes 1.0, its status becomes `human_verified` or `human_corrected`,
   and the whole result is re-validated through the strict schema before saving.
4. When the last flagged field is resolved, the document becomes `reviewed`.
5. The `review_items` row keeps the **extracted value, final value, reviewer, note and time**
   as an audit trail. An item can't be resolved twice.

Processing the same file again (identified by a hash of its contents) replaces its earlier
result and open items rather than duplicating them.

Database tables:

```
documents     id, source_file, doc_type, status, result_json, created_at, updated_at
review_items  id, document_id, field, status (pending|approved|corrected), confidence,
              extracted, final, issues, evidence, reviewer, note, reviewed_at
```

## OCR backends

| backend | install | reads | confidence source |
|---|---|---|---|
| `docling` | `.[docling]` | PDFs and images; layout analysis, table structure, OCR (RapidOCR by default) | OCR cell scores under each item; page `ocr_score` / `parse_score` from Docling's confidence report |
| `paddle` | `.[paddle]` | PDFs (rendered per page) and images | per-box recognition score; boxes on the same baseline are merged into lines, keeping the lowest score |
| `pdftext` | core | digital PDFs only (text layer via pypdfium2) | 1.0: embedded text has no recognition error |
| `auto` (default) | | tries docling, then paddle, then pdftext | |

Docling's tables are flattened into one line per row, so bank statements read the same way from
every backend. Backends are cached after first use because loading models is slow.

## Synthetic samples

`lendlens samples` creates documents for one invented applicant, each with a red
"SYNTHETIC SAMPLE - NOT A REAL DOCUMENT" banner, plus the printed values in `samples/truth/`:

| file | purpose |
|---|---|
| `pan_card.pdf` | KYC; label printed above the value |
| `aadhaar_card.pdf` | KYC; Aadhaar number with a valid Verhoeff check digit |
| `aadhaar_card_bad_checksum.pdf` | **seeded fault**: last digit off by one, so the checksum fails |
| `salary_slip_2026_08.pdf`, `_09.pdf`, `_10.pdf` | three months of income; two-column earnings and deductions |
| `salary_slip_2026_10_tampered.pdf` | **seeded fault**: net pay inflated from 70,500 to 97,500 |
| `bank_statement_2026_q3.pdf` | Aug–Oct 2026: salary credits, loan EMI, rent, UPI, ATM, a refund; lakh-format amounts |
| `*_scan.png` | PAN, Aadhaar, salary slip and bank statement as phone photos: rotated, blurred, noisy, JPEG-compressed; need Docling or PaddleOCR |

## Evaluation and results

`lendlens eval samples --backend docling` compares every extracted field against the answer key:

| metric | meaning | result (Docling 2.156, threshold 0.85, 12 files, 81 fields) |
|---|---|---|
| document type accuracy | right type chosen | **100%** |
| field accuracy | extracted value equals the printed value | **95.1%** (77 / 81) |
| review rate | share of fields sent to a person | **9.9%** (8 / 81) |
| auto-accept precision | auto-accepted fields that are correct | **98.6%** |
| errors caught | wrong values that were routed to review | **3 of 4** |

What went wrong on the scans, and what happened:

| error | caught? | by |
|---|---|---|
| `RAHULESWARAN` on the PAN card scan | yes | name check (two words) and PAN/surname check |
| `RAHULESWARAN` on the Aadhaar card scan | yes | name check |
| `Synthetic B Bank Ltd` (OCR confidence 0.998) | yes | IFSC-to-bank cross-check |
| `GROCERYMART` for `GROCERY MART` in one transaction description | no | amounts and balances were all correct, so the table reconciled |

Both seeded faults (tampered net pay, bad Aadhaar checksum) are caught. On the digital PDFs with
`--backend pdftext`, field accuracy is 100%.

**errors caught** is the number to watch: a wrong value that is auto-accepted reaches
underwriting with nobody having looked at it.

## Command reference

```
lendlens samples  [--out samples] [--no-scans]
lendlens process  PATH... [--backend auto|docling|paddle|pdftext] [--threshold 0.85] [--db FILE] [--json-out DIR]
lendlens queue    [--all] [--db FILE]
lendlens review   ITEM_ID --reviewer NAME [--set VALUE] [--note TEXT] [--db FILE]
lendlens show     DOCUMENT_ID [--db FILE]
lendlens eval     [SAMPLES_DIR] [--backend ...] [--threshold ...] [--json]
lendlens serve    [--host 127.0.0.1] [--port 8000] [--backend ...] [--threshold ...] [--db FILE]
```

`process` prints one line per file and exits non-zero if any file failed:

```
OK     salary_slip_2026_10.pdf                  salary_slip     docling  conf=0.90
REVIEW salary_slip_2026_10_tampered.pdf         salary_slip     docling  conf=0.60  -> gross_earnings, total_deductions, net_pay
REVIEW bank_statement_2026_q3_scan.png          bank_statement  docling  conf=0.54  -> bank_name
```

## Examples

[`examples/`](examples/README.md) has three runnable scripts, with their real output saved in
[`examples/outputs/`](examples/outputs/):

| script | shows |
|---|---|
| `01_extract_one_document.py` | extract a file and print each field's confidence, status and issues |
| `02_review_workflow.py` | the full HITL loop in code: queue, approve, rejected correction, correction, audit trail |
| `03_api_client.py` | upload and review over the HTTP API, including a 422 on a bad Aadhaar |

## Tests

```bash
pytest          # 30 tests, under a second; no OCR models needed
```

| area | covers |
|---|---|
| validators | PAN, Aadhaar Verhoeff and masking, IFSC, amount and date parsing |
| schema | JSON round trip, unknown keys rejected, confidence bounds, missing ⇒ confidence 0, strict typing |
| pipeline | clean documents match the answer key and auto-approve; tampered slip and bad checksum are flagged; low OCR confidence routes to review; dropped table cells; a broken balance; bank name vs IFSC; label without spaces; unknown document rejected; evaluation |
| review queue | only flagged fields queued; resubmission doesn't duplicate; approve/correct flow; invalid corrections rejected; Aadhaar stays masked; dates parsed and age-checked; audit trail |
| web | upload, review page, page image, API queue, 422 on bad input, form review to `reviewed` |

The tests read the digital PDFs through the text layer, and simulate OCR errors by editing the
OCR lines, so they run in CI without Docling installed.

## Project layout

```
pyproject.toml            package, extras (docling, paddle, dev), `lendlens` entry point
src/lendlens/
  schemas.py              strict Pydantic output models
  validators.py           format checks, Verhoeff, IFSC → bank, amount/date parsers
  ocr/
    base.py               OCRLine / OCRDocument, box-to-line grouping
    docling.py            Docling backend with per-cell confidence
    paddle.py             PaddleOCR backend (2.x and 3.x APIs)
    pdftext.py            PDF text-layer backend
    render.py             PDF/image → PNG pages (for OCR and the review UI)
  extractors/
    __init__.py           classifier and dispatch
    common.py             label search and the confidence model
    kyc.py                PAN and Aadhaar
    income.py             salary slip
    bank.py               bank statement and transaction table
  pipeline.py             OCR → classify → extract → route
  review_queue.py         SQLite queue, validated corrections, audit trail
  web.py                  FastAPI review UI and JSON API
  synth.py                synthetic documents and answer key
  evaluate.py             accuracy and routing metrics
  cli.py                  `lendlens` command
tests/                    30 tests
examples/                 runnable examples and their saved outputs
docs/web-ui.md            web UI guide with screenshots
samples/                  generated documents (lendlens samples)
data/                     review database and uploads (git-ignored)
```

## Privacy and security

- Only synthetic documents are included or generated. Don't put real customer documents through a
  local demo setup.
- Aadhaar numbers are never stored in full: they are validated, then masked to the last four digits
  in the output, the evidence text and the database.
- The web server has **no authentication**. It listens on `127.0.0.1` by default; put it behind
  your own login before exposing it anywhere.
- All page content in the UI is HTML-escaped.

## Limitations and next steps

- **Bank lookup**: the IFSC-to-bank table only knows the synthetic bank. Real use needs the RBI IFSC master list.
- **PaddleOCR** support is written for both the 2.x and 3.x APIs but hasn't been run in this
  environment; Docling is the tested OCR path.
- **Rule-based extraction** fits the layouts it was written for. An LLM extraction step (e.g. Claude
  with structured outputs, constrained to these same Pydantic schemas) would handle unfamiliar
  layouts, while the same validators and review queue keep the HITL guarantees.
- **Cross-document checks** would strengthen fraud detection: name and PAN consistent across KYC,
  slips and statement; salary-slip net pay matching the NEFT salary credits in the statement.
- **Multi-page scans**: the scan generator renders page 1 only; multi-page PDFs are fully supported.
- **Reviewer identity** is a free-text name; production needs real authentication and roles.
