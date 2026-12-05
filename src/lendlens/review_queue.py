"""SQLite-backed human-in-the-loop review queue.

Every processed document is stored with its full ExtractionResult JSON. Each
field that needs review becomes a ``review_items`` row. A reviewer either
approves the extracted value or submits a correction; corrections are parsed
into the field's schema type and run through the same format checks used at
extraction time, so a reviewer cannot put an invalid PAN into the record.
When the last open item of a document is resolved, the document becomes
``reviewed``. The review rows are kept as an audit trail.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from pydantic import TypeAdapter, ValidationError

from .schemas import DocumentStatus, ExtractionResult, FieldStatus
from .validators import FORMAT_CHECKS, check_aadhaar, mask_aadhaar

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id          TEXT PRIMARY KEY,
    source_file TEXT NOT NULL,
    doc_type    TEXT NOT NULL,
    status      TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id  TEXT NOT NULL REFERENCES documents(id),
    field        TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending',   -- pending | approved | corrected
    confidence   REAL NOT NULL,
    extracted    TEXT,                               -- JSON of the extracted value
    final        TEXT,                               -- JSON of the reviewed value
    issues       TEXT NOT NULL,                      -- JSON list
    evidence     TEXT,
    reviewer     TEXT,
    note         TEXT,
    reviewed_at  TEXT,
    UNIQUE (document_id, field)
);
"""


class ReviewError(ValueError):
    pass


@dataclass
class ReviewItem:
    id: int
    document_id: str
    doc_type: str
    source_file: str
    field: str
    status: str
    confidence: float
    extracted: Any
    final: Any
    issues: list[str]
    evidence: str | None
    reviewer: str | None
    note: str | None
    reviewed_at: str | None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ReviewQueue:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # --- ingest ---------------------------------------------------------------

    def submit(self, result: ExtractionResult) -> int:
        """Store a result and enqueue its low-confidence fields. Returns the number enqueued.

        Re-submitting the same file replaces its earlier result and open items.
        """
        now = _now()
        with self._conn() as c:
            c.execute("DELETE FROM review_items WHERE document_id = ?", (result.document_id,))
            c.execute(
                "INSERT OR REPLACE INTO documents VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    result.document_id,
                    result.source_file,
                    result.document.doc_type.value,
                    result.status.value,
                    result.model_dump_json(),
                    now,
                    now,
                ),
            )
            fields = result.fields()
            for name in result.fields_needing_review:
                f = fields[name]
                c.execute(
                    "INSERT INTO review_items (document_id, field, confidence, extracted, issues, evidence)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        result.document_id,
                        name,
                        f.confidence,
                        json.dumps(f.model_dump(mode="json")["value"]),
                        json.dumps(f.issues),
                        f.evidence.text if f.evidence else None,
                    ),
                )
        return len(result.fields_needing_review)

    # --- queries --------------------------------------------------------------

    def items(self, status: str | None = "pending", document_id: str | None = None) -> list[ReviewItem]:
        sql = (
            "SELECT r.*, d.doc_type, d.source_file FROM review_items r JOIN documents d ON d.id = r.document_id"
            " WHERE 1=1"
        )
        args: list[Any] = []
        if status:
            sql += " AND r.status = ?"
            args.append(status)
        if document_id:
            sql += " AND r.document_id = ?"
            args.append(document_id)
        sql += " ORDER BY r.confidence ASC, r.id ASC"
        with self._conn() as c:
            rows = c.execute(sql, args).fetchall()
        return [self._item(r) for r in rows]

    def item(self, item_id: int) -> ReviewItem:
        with self._conn() as c:
            row = c.execute(
                "SELECT r.*, d.doc_type, d.source_file FROM review_items r"
                " JOIN documents d ON d.id = r.document_id WHERE r.id = ?",
                (item_id,),
            ).fetchone()
        if row is None:
            raise ReviewError(f"no review item {item_id}")
        return self._item(row)

    def documents(self) -> list[dict]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT d.id, d.source_file, d.doc_type, d.status, d.updated_at,"
                " SUM(r.status = 'pending') AS pending, COUNT(r.id) AS flagged"
                " FROM documents d LEFT JOIN review_items r ON r.document_id = d.id"
                " GROUP BY d.id ORDER BY d.status = 'pending_review' DESC, d.updated_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def result(self, document_id: str) -> ExtractionResult:
        with self._conn() as c:
            row = c.execute("SELECT result_json FROM documents WHERE id = ?", (document_id,)).fetchone()
        if row is None:
            raise ReviewError(f"no document {document_id}")
        return ExtractionResult.model_validate_json(row["result_json"])

    def stats(self) -> dict[str, int]:
        with self._conn() as c:
            docs = dict(c.execute("SELECT status, COUNT(*) FROM documents GROUP BY status").fetchall())
            items = dict(c.execute("SELECT status, COUNT(*) FROM review_items GROUP BY status").fetchall())
        return {
            "documents": sum(docs.values()),
            **{f"documents_{k}": v for k, v in docs.items()},
            **{f"fields_{k}": v for k, v in items.items()},
        }

    # --- decisions ------------------------------------------------------------

    def approve(self, item_id: int, reviewer: str, note: str | None = None) -> ExtractionResult:
        item = self.item(item_id)
        if item.extracted is None:
            raise ReviewError("nothing was extracted for this field; submit a correction instead")
        return self._resolve(item, reviewer, note, raw=None)

    def correct(self, item_id: int, value: Any, reviewer: str, note: str | None = None) -> ExtractionResult:
        return self._resolve(self.item(item_id), reviewer, note, raw=value)

    def _resolve(self, item: ReviewItem, reviewer: str, note: str | None, raw: Any) -> ExtractionResult:
        if item.status != "pending":
            raise ReviewError(f"item {item.id} is already {item.status}")
        if not reviewer.strip():
            raise ReviewError("reviewer name is required")

        result = self.result(item.document_id)
        field = getattr(result.document, item.field)

        if raw is None:
            new_value, status, item_status = field.value, FieldStatus.HUMAN_VERIFIED, "approved"
        else:
            new_value = self._coerce(result, item.field, raw)
            status, item_status = FieldStatus.HUMAN_CORRECTED, "corrected"

        # A human decision replaces the model score: the field is now ground truth.
        updated = field.model_copy(update={"value": new_value, "confidence": 1.0, "status": status})
        # Re-validate through the strict schema rather than trusting model_copy.
        setattr(result.document, item.field, type(field).model_validate(updated.model_dump()))
        result.fields_needing_review = [f for f in result.fields_needing_review if f != item.field]
        if not result.fields_needing_review:
            result.status = DocumentStatus.REVIEWED
        result.overall_confidence = min(f.confidence for f in result.fields().values())
        result = ExtractionResult.model_validate_json(result.model_dump_json())

        now = _now()
        with self._conn() as c:
            c.execute(
                "UPDATE review_items SET status = ?, final = ?, reviewer = ?, note = ?, reviewed_at = ?"
                " WHERE id = ?",
                (
                    item_status,
                    json.dumps(getattr(result.document, item.field).model_dump(mode="json")["value"]),
                    reviewer.strip(),
                    note,
                    now,
                    item.id,
                ),
            )
            c.execute(
                "UPDATE documents SET status = ?, result_json = ?, updated_at = ? WHERE id = ?",
                (result.status.value, result.model_dump_json(), now, item.document_id),
            )
        return result

    @staticmethod
    def _coerce(result: ExtractionResult, field_name: str, raw: Any) -> Any:
        """Parse a reviewer's input into the field's declared type and check its format."""
        field_type = type(getattr(result.document, field_name))
        value_type = field_type.model_fields["value"].annotation
        if isinstance(raw, str):
            raw = raw.strip()
            if field_name in ("pan", "employee_pan", "ifsc", "gender"):
                raw = raw.upper()
            if field_name == "aadhaar_number_masked":
                # Reviewer types the full number from the card; we check it, then store it masked.
                if issue := check_aadhaar(raw):
                    raise ReviewError(issue)
                raw = mask_aadhaar(raw)
        try:
            if isinstance(raw, str) and raw.startswith("["):
                # A corrected transaction table arrives as JSON text.
                value = TypeAdapter(value_type).validate_json(raw)
            else:
                # Lax mode so "2026-10-31" -> date and "70500" -> Decimal.
                value = TypeAdapter(value_type).validate_python(raw)
        except ValidationError as e:
            raise ReviewError(f"invalid value for {field_name}: {e.errors()[0]['msg']}") from e
        if value is None:
            raise ReviewError("a correction must provide a value")
        if (check := FORMAT_CHECKS.get(field_name)) and (issue := check(value)):
            raise ReviewError(issue)
        return value

    @staticmethod
    def _item(row: sqlite3.Row) -> ReviewItem:
        return ReviewItem(
            id=row["id"],
            document_id=row["document_id"],
            doc_type=row["doc_type"],
            source_file=row["source_file"],
            field=row["field"],
            status=row["status"],
            confidence=row["confidence"],
            extracted=json.loads(row["extracted"]) if row["extracted"] is not None else None,
            final=json.loads(row["final"]) if row["final"] is not None else None,
            issues=json.loads(row["issues"]),
            evidence=row["evidence"],
            reviewer=row["reviewer"],
            note=row["note"],
            reviewed_at=row["reviewed_at"],
        )
