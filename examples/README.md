# Examples

Run these from the project root with the virtualenv active, after generating the samples:

```bash
source .venv/bin/activate
lendlens samples
```

The output of each run is saved in [`outputs/`](outputs/), so you can read the results without
running anything.

## 1. Extract one document: `01_extract_one_document.py`

Reads a file, prints every field with its confidence, status and issues, and writes the full
`ExtractionResult` JSON to `outputs/<file>.json`.

```bash
python examples/01_extract_one_document.py samples/salary_slip_2026_10.pdf --backend pdftext
python examples/01_extract_one_document.py samples/bank_statement_2026_q3_scan.png --backend docling
python examples/01_extract_one_document.py samples/pan_card_scan.png --backend docling
```

Clean digital salary slip ([output](outputs/01_salary_slip_pdftext.txt), [JSON](outputs/salary_slip_2026_10.json)):

```
status      auto_approved
field                      conf  status         value
employer_name             0.900  auto_accepted  Acme Synthetic Technologies Pvt Ltd
employee_name             1.000  auto_accepted  RAHUL ESWARAN
...
net_pay                   1.000  auto_accepted  70500.00
```

Phone-photo bank statement through Docling ([output](outputs/01_bank_statement_scan_docling.txt), [JSON](outputs/bank_statement_2026_q3_scan.json)).
OCR misread the bank name and was confident about it; the IFSC cross-check caught it:

```
bank_name                 0.539  needs_review   Synthetic B Bank Ltd
                                 ! IFSC SYNB belongs to 'Synthetic Bank Ltd'
account_number            0.986  auto_accepted  50100123456789
transactions              0.930  auto_accepted  22 rows
```

Phone-photo PAN card ([output](outputs/01_pan_card_scan_docling.txt), [JSON](outputs/pan_card_scan.json)).
OCR dropped the space in the name, which trips two checks:

```
pan                       0.570  needs_review   ABCPE1234F
                                 ! 5th character 'E' does not match surname 'RAHULESWARAN'
name                      0.475  needs_review   RAHULESWARAN
                                 ! Name has a single word; expected first and last name
```

## 2. Review workflow in code: `02_review_workflow.py`

```bash
python examples/02_review_workflow.py
```

Processes the tampered salary slip, then plays a reviewer: approves two fields, has an invalid
correction rejected, corrects net pay, and prints the audit trail
([output](outputs/02_review_workflow.txt)):

```
salary_slip_2026_10_tampered.pdf: pending_review, 3 fields queued
  #3 net_pay            conf=0.60 value=97500.00
     evidence: Net Pay: Rs. 97,500.00
     issue:    gross 85000.00 - deductions 14500.00 = 70500.00, but net pay reads 97500.00
...
reviewer tries to save 'seventy thousand' as net pay
  rejected: invalid value for net_pay: Input should be a valid decimal
reviewer corrects net_pay to 70500.00

document status: reviewed
net_pay: 70500.00 (human_corrected)

audit trail:
  net_pay            corrected extracted=97500.00 final=70500.00 by asha at ...  note: gross - deductions; matches NEFT salary credit
```

Compare the document [before](outputs/salary_slip_tampered_before_review.json) and
[after](outputs/salary_slip_tampered_after_review.json) review: `status` goes from
`pending_review` to `reviewed`, `net_pay` changes value with status `human_corrected` and
confidence 1.0, and the original issues stay on the field as a record of why it was checked.

## 3. HTTP API client: `03_api_client.py`

```bash
lendlens serve --backend pdftext          # in one terminal
python examples/03_api_client.py samples/aadhaar_card_bad_checksum.pdf
```

Uploads a document, reads its review items, and resolves them through the JSON API
([output](outputs/03_api_client.txt)):

```
uploaded aadhaar_card_bad_checksum.pdf -> document 1a99aee2bc3a0d3a
status pending_review, needs review: ['aadhaar_number_masked']

#1 aadhaar_number_masked conf=0.5 value='XXXX XXXX 0125'
  issues: ['Aadhaar checksum (Verhoeff) failed']
  wrong number -> 422 Aadhaar checksum (Verhoeff) failed
  correct -> document status reviewed
```

## Command-line equivalents

```bash
lendlens process samples/ --json-out out/     # everything in examples 1, for a whole folder
lendlens queue                                # list open review items
lendlens review 3 --reviewer asha             # approve item 3
lendlens review 3 --reviewer asha --set 70500.00 --note "matches bank credit"
lendlens show <document_id>                   # current JSON for a document
lendlens eval samples --backend docling       # accuracy and review-routing metrics
```
