# LendLens review web UI

The review UI is where a person checks the fields the pipeline was not sure about. It is a
FastAPI app (`src/lendlens/web.py`) with server-rendered HTML: no JavaScript build and no
front-end dependencies. It follows the system light/dark setting.

```bash
lendlens serve                                   # http://127.0.0.1:8000, OCR backend "auto"
lendlens serve --backend docling --port 8080     # pick the OCR backend for uploads
lendlens serve --db data/demo.db --threshold 0.9 # a different queue / stricter routing
```

| option | default | meaning |
|---|---|---|
| `--db` | `data/lendlens.db` | SQLite review queue (created if missing) |
| `--backend` | `auto` | OCR for uploaded files: `auto`, `docling`, `paddle`, `pdftext` |
| `--threshold` | `0.85` | fields below this confidence are sent to review |
| `--host`, `--port` | `127.0.0.1`, `8000` | where to listen |

Uploaded files are saved to `data/uploads/`. The server has no login, so keep it on
`127.0.0.1` or put it behind your own authentication; it is built for synthetic data.

The screenshots below come from a demo queue built from every synthetic sample, read by Docling:

```bash
lendlens samples
lendlens process samples/ --db data/demo.db
lendlens serve --db data/demo.db
```

---

## 1. Dashboard: `/`

![Dashboard](images/01-dashboard.png)

- **Counters** across the top: documents by status, and review items by outcome
  (`fields pending`, `fields approved`, `fields corrected`).
- **Process a document**: upload a PDF or image. It is read, classified and extracted straight
  away, and you land on its review page.
- **Document list**: documents waiting for review come first. *Review items* shows
  `open / flagged`: how many fields still need a decision out of how many were sent to review.

| document status | meaning |
|---|---|
| `auto_approved` | every field scored at or above the threshold with no issues; nobody needs to look |
| `pending_review` | at least one field is waiting for a reviewer |
| `reviewed` | every flagged field has been approved or corrected by a person |

---

## 2. Document review page: `/documents/{id}`

![Tampered salary slip](images/02-review-tampered-slip.png)

The source page sits on the left and the extracted fields on the right, so the reviewer
compares each value with the document itself.

For each field:

| column | what it shows |
|---|---|
| **Field** | schema field name |
| **Value / evidence** | the extracted value; below it, in monospace, the exact OCR line it came from with its page number (`p1: Net Pay: Rs. 97,500.00`); in red, every reason it was flagged |
| **Conf.** | field confidence, 0 to 1 |
| **Status** | `auto_accepted`, `needs_review`, `human_verified` or `human_corrected` |

Flagged rows are highlighted and carry a review form:

- **Approve as read**: the extracted value is right. Status becomes `human_verified`.
- **Save correction**: type the right value and save. It is parsed into the field's type and
  checked, and on success the status becomes `human_corrected`.
- **reviewer** (required) is remembered in a cookie for 30 days; **note** is optional and kept in the audit trail.

Either way the field's confidence becomes 1.0. When the last flagged field is resolved, the
document's status changes to `reviewed`. The **JSON** link in the header opens the current
`ExtractionResult`.

The example above is the **tampered salary slip**: net pay was inflated to 97,500.00, so
gross − deductions no longer equals net. All three numbers are flagged, because the
arithmetic can't tell which one is wrong. That decision is for the reviewer.

### Scans: confident OCR errors

![PAN card scan](images/03-review-pan-scan.png)

On the phone-photo PAN card, OCR read the name as `RAHULESWARAN`. The name check expects at
least two words, and the PAN cross-check (the 5th character of an individual's PAN is the
first letter of the surname) fails as well, so both fields are queued.

![Bank statement scan](images/04-review-bank-scan.png)

On the bank statement scan, OCR read the header as `Synthetic B Bank Ltd` and was 99.8% sure
of it. The IFSC's first four letters identify the bank, which disagrees with that name, and
that is what flags the field. The **transactions** row has a *Show rows* toggle that expands
the full parsed table; every running balance was checked during extraction.

### Rejected corrections

![Validation error](images/05-validation-error.png)

A correction that fails validation is not saved: the page reloads with the reason in a red
banner and the item stays open. What gets checked:

| field | correction must be |
|---|---|
| amounts (`net_pay`, `opening_balance`, ...) | a number, e.g. `70500` or `70500.00` |
| dates (`date_of_birth`, `period_start`, ...) | `YYYY-MM-DD`; a date of birth must imply age 18–100 |
| `pan`, `employee_pan` | valid PAN format with a valid holder-type letter |
| `aadhaar_number_masked` | the **full** 12-digit number from the card; it must pass the Verhoeff checksum, and only the masked form is stored |
| `ifsc` | valid IFSC format |
| names | letters, at least two words |
| `pay_period` | `YYYY-MM` |
| `gender` | `MALE`, `FEMALE` or `TRANSGENDER` |
| `transactions` | a JSON array of rows (`date`, `description`, `debit`, `credit`, `balance`), edited in the text box |

### After review

![Reviewed Aadhaar](images/06-reviewed-aadhaar.png)

A resolved field shows who decided, when, and whether they approved or corrected it. The
original extracted value, the final value and the note are kept in the `review_items` table.

### Narrow screens

![Narrow layout](images/07-narrow-review.png)

Below 900px wide, the page image stacks above the field table.

---

## JSON API

The same server exposes the queue for other systems, such as a loan origination system or a
reviewer tool of your own.

| method | path | purpose |
|---|---|---|
| `GET` | `/api/documents` | all documents with status and open/flagged counts |
| `GET` | `/api/documents/{id}` | the current `ExtractionResult` JSON (reflects reviews) |
| `GET` | `/api/queue?status=pending` | review items, lowest confidence first; `status=` (empty) for all, or `approved` / `corrected` |
| `POST` | `/api/review/{item_id}` | resolve an item (body below) |
| `POST` | `/upload` | multipart `file`; responds `303` to `/documents/{id}` |
| `GET` | `/documents/{id}/page/{n}.png` | rendered source page |

```bash
# approve
curl -X POST localhost:8000/api/review/3 -H 'content-type: application/json' \
     -d '{"reviewer": "asha", "action": "approve"}'

# correct, with a note
curl -X POST localhost:8000/api/review/3 -H 'content-type: application/json' \
     -d '{"reviewer": "asha", "action": "correct", "value": "70500.00", "note": "matches bank credit"}'
```

A successful review returns the updated `ExtractionResult`. A rejected correction returns
`422` with the reason in `detail`, for example `{"detail": "Aadhaar checksum (Verhoeff) failed"}`.
See [`examples/03_api_client.py`](../examples/03_api_client.py) for a complete client.
