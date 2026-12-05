"""Review UI and JSON API (FastAPI).

Reviewers see the source page next to the extracted fields, with low-confidence
fields highlighted, the OCR evidence line and the reasons they were flagged.
"""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel

from .ocr.render import render_page_png
from .pipeline import DEFAULT_THRESHOLD, process_file
from .review_queue import ReviewError, ReviewQueue
from .schemas import FieldStatus

CSS = """
:root { --bg:#f7f7f5; --panel:#fff; --text:#1d1d1b; --muted:#6b6b66; --line:#e2e1dc;
        --warn:#fff4d6; --warn-line:#e7b93c; --ok:#e7f5ec; --ok-text:#1d6b3a; --bad:#fde8e8; --bad-text:#a3271f;
        --accent:#2753c9; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#161615; --panel:#1f1f1d; --text:#ecebe6; --muted:#9b9a93; --line:#34332f;
          --warn:#3a3016; --warn-line:#a7842a; --ok:#173323; --ok-text:#8fd6a8; --bad:#3d1d1b; --bad-text:#f2a29b;
          --accent:#8aa8ff; }
}
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--text); font:14px/1.45 system-ui, -apple-system, sans-serif; }
header { padding:14px 20px; border-bottom:1px solid var(--line); display:flex; gap:16px; align-items:baseline; flex-wrap:wrap; }
header a { color:inherit; text-decoration:none; font-weight:600; }
main { padding:20px; max-width:1400px; margin:0 auto; }
a { color:var(--accent); }
table { border-collapse:collapse; width:100%; background:var(--panel); }
th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
th { font-size:12px; color:var(--muted); font-weight:600; }
.pill { display:inline-block; padding:1px 8px; border-radius:99px; font-size:12px; white-space:nowrap; }
.s-auto_approved, .s-auto_accepted, .s-human_verified, .s-human_corrected, .s-reviewed, .s-approved, .s-corrected { background:var(--ok); color:var(--ok-text); }
.s-pending_review, .s-needs_review, .s-pending { background:var(--warn); }
.stats { display:flex; gap:12px; flex-wrap:wrap; margin-bottom:20px; }
.stat { background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:10px 14px; min-width:120px; }
.stat b { display:block; font-size:22px; }
.split { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.2fr); gap:20px; }
@media (max-width: 900px) { .split { grid-template-columns:1fr; } }
.page img { width:100%; border:1px solid var(--line); background:#fff; }
tr.flag { background:var(--warn); }
tr.flag td:first-child { border-left:3px solid var(--warn-line); }
.issues { color:var(--bad-text); font-size:12px; margin:4px 0 0; padding-left:16px; }
.evidence { color:var(--muted); font-size:12px; font-family:ui-monospace, monospace; }
.conf { font-variant-numeric:tabular-nums; }
form.review { display:flex; flex-direction:column; gap:6px; margin-top:6px; }
form.review .row { display:flex; gap:6px; flex-wrap:wrap; }
input[type=text], textarea { background:var(--panel); color:var(--text); border:1px solid var(--line); border-radius:6px; padding:5px 8px; font:inherit; min-width:0; flex:1; }
button { border:1px solid var(--line); background:var(--panel); color:var(--text); border-radius:6px; padding:5px 10px; cursor:pointer; font:inherit; }
button.primary { background:var(--accent); color:#fff; border-color:var(--accent); }
.msg { padding:10px 14px; border-radius:8px; margin-bottom:16px; background:var(--bad); color:var(--bad-text); }
.msg.ok { background:var(--ok); color:var(--ok-text); }
.muted { color:var(--muted); }
.upload { background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:12px 14px; margin-bottom:20px; display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
.scroll { overflow-x:auto; }
"""


class ReviewBody(BaseModel):
    reviewer: str
    action: str  # "approve" | "correct"
    value: object | None = None
    note: str | None = None


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><html lang=en><head><meta charset=utf-8>"
        f"<meta name=viewport content='width=device-width, initial-scale=1'>"
        f"<title>{escape(title)} · LendLens</title><style>{CSS}</style></head><body>"
        f"<header><a href='/'>LendLens</a><span class=muted>loan document review · synthetic data only</span></header>"
        f"<main>{body}</main></body></html>"
    )


def _display(value) -> str:
    if value is None:
        return "<span class=muted>(missing)</span>"
    if isinstance(value, list):
        return f"{len(value)} transactions"
    return escape(str(value))


def _transactions_table(txns: list[dict]) -> str:
    rows = "".join(
        f"<tr><td>{escape(t['date'])}</td><td>{escape(t['description'])}</td>"
        f"<td class=conf>{escape(t['debit'] or '')}</td><td class=conf>{escape(t['credit'] or '')}</td>"
        f"<td class=conf>{escape(t['balance'])}</td></tr>"
        for t in txns
    )
    return (
        "<details><summary>Show rows</summary><div class=scroll><table><tr><th>Date</th><th>Description</th>"
        f"<th>Debit</th><th>Credit</th><th>Balance</th></tr>{rows}</table></div></details>"
    )


def create_app(
    db_path: str | Path = "data/lendlens.db",
    backend: str = "auto",
    threshold: float = DEFAULT_THRESHOLD,
    upload_dir: str | Path = "data/uploads",
) -> FastAPI:
    queue = ReviewQueue(db_path)
    upload_dir = Path(upload_dir)
    app = FastAPI(title="LendLens")

    # --- HTML -------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def index(msg: str | None = None):
        stats = queue.stats()
        tiles = "".join(
            f"<div class=stat><span class=muted>{escape(k.replace('_', ' '))}</span><b>{v}</b></div>"
            for k, v in stats.items()
        )
        rows = "".join(
            f"<tr><td><a href='/documents/{d['id']}'>{escape(Path(d['source_file']).name)}</a></td>"
            f"<td>{escape(d['doc_type'])}</td><td><span class='pill s-{d['status']}'>{d['status']}</span></td>"
            f"<td>{d['pending'] or 0} open / {d['flagged']} flagged</td><td class=muted>{escape(d['updated_at'])}</td></tr>"
            for d in queue.documents()
        )
        banner = f"<div class='msg ok'>{escape(msg)}</div>" if msg else ""
        return _page(
            "Review queue",
            f"{banner}<div class=stats>{tiles}</div>"
            "<form class=upload method=post action='/upload' enctype='multipart/form-data'>"
            "<b>Process a document</b><input type=file name=file accept='.pdf,.png,.jpg,.jpeg,.tif,.tiff' required>"
            "<button class=primary>Upload</button><span class=muted>synthetic samples only</span></form>"
            "<div class=scroll><table><tr><th>Document</th><th>Type</th><th>Status</th><th>Review items</th><th>Updated</th></tr>"
            f"{rows or '<tr><td colspan=5 class=muted>No documents yet. Run <code>lendlens process samples/</code>.</td></tr>'}"
            "</table></div>",
        )

    @app.get("/documents/{doc_id}", response_class=HTMLResponse)
    def document_view(doc_id: str, request: Request, error: str | None = None):
        try:
            result = queue.result(doc_id)
        except ReviewError:
            raise HTTPException(404, "document not found")
        items = {i.field: i for i in queue.items(status=None, document_id=doc_id)}
        reviewer = request.cookies.get("reviewer", "")

        rows = []
        for name, f in result.fields().items():
            item = items.get(name)
            flagged = f.status == FieldStatus.NEEDS_REVIEW
            value_json = f.model_dump(mode="json")["value"]
            cell = _display(value_json)
            if name == "transactions" and value_json:
                cell += _transactions_table(value_json)
            if f.evidence:
                cell += f"<div class=evidence>p{f.evidence.page}: {escape(f.evidence.text)}</div>"
            issues = item.issues if item else f.issues
            if issues:
                cell += "<ul class=issues>" + "".join(f"<li>{escape(i)}</li>" for i in issues) + "</ul>"
            if item and item.status != "pending":
                cell += f"<div class=muted>{item.status} by {escape(item.reviewer or '')} at {escape(item.reviewed_at or '')}</div>"
            if flagged and item:
                prefill = json.dumps(value_json, indent=1) if isinstance(value_json, list) else (value_json or "")
                if name == "aadhaar_number_masked":
                    prefill = ""
                    hint = "enter the full 12-digit number from the card; it is checked then masked"
                elif name == "transactions":
                    hint = "edit the JSON rows"
                else:
                    hint = "corrected value"
                field_input = (
                    f"<textarea name=value rows=6 placeholder='{hint}'>{escape(prefill)}</textarea>"
                    if name == "transactions"
                    else f"<input type=text name=value value='{escape(str(prefill))}' placeholder='{hint}'>"
                )
                cell += (
                    f"<form class=review method=post action='/review/{item.id}'>"
                    f"{field_input}"
                    f"<div class=row><input type=text name=reviewer value='{escape(reviewer)}' placeholder='reviewer' required>"
                    f"<input type=text name=note placeholder='note (optional)'></div>"
                    f"<div class=row><button name=action value=approve>Approve as read</button>"
                    f"<button class=primary name=action value=correct>Save correction</button></div></form>"
                )
            rows.append(
                f"<tr class='{'flag' if flagged else ''}'><td><b>{escape(name)}</b></td><td>{cell}</td>"
                f"<td class=conf>{f.confidence:.2f}</td><td><span class='pill s-{f.status.value}'>{f.status.value}</span></td></tr>"
            )

        pages = "".join(
            f"<div class=page><img alt='page {n}' src='/documents/{doc_id}/page/{n}.png' loading=lazy></div>"
            for n in range(1, result.page_count + 1)
        )
        err = f"<div class=msg>{escape(error)}</div>" if error else ""
        doc = result.document
        return _page(
            Path(result.source_file).name,
            f"{err}<h2>{escape(Path(result.source_file).name)} "
            f"<span class='pill s-{result.status.value}'>{result.status.value}</span></h2>"
            f"<p class=muted>{doc.doc_type.value} · OCR: {escape(result.ocr_backend)} · threshold {result.review_threshold:.2f}"
            f" · overall confidence {result.overall_confidence:.2f} · <a href='/api/documents/{doc_id}'>JSON</a></p>"
            f"<div class=split><div>{pages}</div><div class=scroll><table>"
            f"<tr><th>Field</th><th>Value / evidence</th><th>Conf.</th><th>Status</th></tr>{''.join(rows)}</table></div></div>",
        )

    @app.get("/documents/{doc_id}/page/{page}.png")
    def page_image(doc_id: str, page: int):
        try:
            result = queue.result(doc_id)
        except ReviewError:
            raise HTTPException(404, "document not found")
        path = Path(result.source_file)
        if not path.exists() or not 1 <= page <= result.page_count:
            raise HTTPException(404, "page not available")
        return Response(render_page_png(path, page), media_type="image/png")

    @app.post("/review/{item_id}")
    def review_form(
        item_id: int,
        action: str = Form(...),
        reviewer: str = Form(...),
        value: str = Form(""),
        note: str = Form(""),
    ):
        try:
            item = queue.item(item_id)
        except ReviewError:
            raise HTTPException(404, "review item not found")
        try:
            if action == "approve":
                queue.approve(item_id, reviewer, note or None)
            else:
                queue.correct(item_id, value, reviewer, note or None)
            url = f"/documents/{item.document_id}"
        except ReviewError as e:
            url = f"/documents/{item.document_id}?error={quote(f'{item.field}: {e}')}"
        resp = RedirectResponse(url, status_code=303)
        resp.set_cookie("reviewer", reviewer.strip(), max_age=30 * 86400, samesite="lax")
        return resp

    @app.post("/upload")
    async def upload(file: UploadFile = File(...)):
        upload_dir.mkdir(parents=True, exist_ok=True)
        name = Path(file.filename or "upload").name
        dest = upload_dir / name
        dest.write_bytes(await file.read())
        try:
            result = process_file(dest, backend=backend, threshold=threshold)
        except Exception as e:
            return RedirectResponse(f"/?msg={quote(f'Could not process {name}: {e}')}", status_code=303)
        queue.submit(result)
        return RedirectResponse(f"/documents/{result.document_id}", status_code=303)

    # --- JSON API ---------------------------------------------------------------

    @app.get("/api/documents")
    def api_documents():
        return queue.documents()

    @app.get("/api/documents/{doc_id}")
    def api_document(doc_id: str):
        try:
            return json.loads(queue.result(doc_id).model_dump_json())
        except ReviewError:
            raise HTTPException(404, "document not found")

    @app.get("/api/queue")
    def api_queue(status: str = "pending"):
        return [i.__dict__ for i in queue.items(status=status or None)]

    @app.post("/api/review/{item_id}")
    def api_review(item_id: int, body: ReviewBody):
        try:
            if body.action == "approve":
                result = queue.approve(item_id, body.reviewer, body.note)
            elif body.action == "correct":
                result = queue.correct(item_id, body.value, body.reviewer, body.note)
            else:
                raise HTTPException(422, "action must be 'approve' or 'correct'")
        except ReviewError as e:
            raise HTTPException(422, str(e))
        return json.loads(result.model_dump_json())

    return app
