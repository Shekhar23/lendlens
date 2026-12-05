"""Example 3: drive the review service over HTTP.

Start the server first:

    lendlens serve --backend pdftext

then:

    python examples/03_api_client.py samples/aadhaar_card_bad_checksum.pdf

Uploads a document, lists its open review items, and resolves them through the JSON API.
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8000"


def main() -> None:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "samples/aadhaar_card_bad_checksum.pdf")
    with httpx.Client(base_url=BASE) as client:
        with path.open("rb") as f:
            r = client.post("/upload", files={"file": (path.name, f)}, follow_redirects=False)
        # A successful upload redirects (303) to the document's review page.
        location = r.headers.get("location", "")
        if r.status_code != 303 or not location.startswith("/documents/"):
            sys.exit(f"upload failed: {r.status_code} {location}")
        doc_id = location.rsplit("/", 1)[-1]
        print(f"uploaded {path.name} -> document {doc_id}  ({BASE}/documents/{doc_id})")

        doc = client.get(f"/api/documents/{doc_id}").json()
        print(f"status {doc['status']}, needs review: {doc['fields_needing_review']}")

        items = [i for i in client.get("/api/queue").json() if i["document_id"] == doc_id]
        for item in items:
            print(f"\n#{item['id']} {item['field']} conf={item['confidence']} value={item['extracted']!r}")
            print(f"  issues: {item['issues']}")

            if item["field"] == "aadhaar_number_masked":
                # A wrong number is rejected with HTTP 422 and the reason.
                bad = client.post(
                    f"/api/review/{item['id']}",
                    json={"reviewer": "api-demo", "action": "correct", "value": "2345 6789 0125"},
                )
                print(f"  wrong number -> {bad.status_code} {bad.json()['detail']}")
                # The reviewer reads the full number off the card; it is validated, then stored masked.
                body = {"reviewer": "api-demo", "action": "correct", "value": "2345 6789 0124"}
            else:
                body = {"reviewer": "api-demo", "action": "approve"}
            ok = client.post(f"/api/review/{item['id']}", json=body)
            ok.raise_for_status()
            print(f"  {body['action']} -> document status {ok.json()['status']}")


if __name__ == "__main__":
    main()
