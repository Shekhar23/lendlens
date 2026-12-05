"""Command line: lendlens samples | process | queue | review | show | eval | serve"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .ocr import BACKENDS
from .ocr.render import IMAGE_SUFFIXES
from .pipeline import DEFAULT_THRESHOLD, process_file
from .review_queue import ReviewError, ReviewQueue

DEFAULT_DB = "data/lendlens.db"


def _files(paths: list[str]) -> list[Path]:
    out = []
    for p in map(Path, paths):
        if p.is_dir():
            out += sorted(f for f in p.iterdir() if f.suffix.lower() in IMAGE_SUFFIXES | {".pdf"})
        else:
            out.append(p)
    return out


def cmd_samples(args) -> int:
    from .synth import generate

    for path in generate(Path(args.out), scans=not args.no_scans):
        print(path)
    print(f"ground truth: {Path(args.out) / 'truth'}")
    return 0


def cmd_process(args) -> int:
    queue = ReviewQueue(args.db)
    out_dir = Path(args.json_out) if args.json_out else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    for path in _files(args.paths):
        try:
            result = process_file(path, backend=args.backend, threshold=args.threshold)
        except Exception as e:
            failures += 1
            print(f"FAIL  {path.name}: {e}", file=sys.stderr)
            continue
        queued = queue.submit(result)
        if out_dir:
            (out_dir / f"{path.stem}.json").write_text(result.model_dump_json(indent=2))
        flag = "REVIEW" if queued else "OK    "
        print(
            f"{flag} {path.name:40} {result.document.doc_type.value:15} {result.ocr_backend:8}"
            f" conf={result.overall_confidence:.2f}"
            + (f"  -> {', '.join(result.fields_needing_review)}" if queued else "")
        )
    return 1 if failures else 0


def cmd_queue(args) -> int:
    items = ReviewQueue(args.db).items(status=None if args.all else "pending")
    if not items:
        print("review queue is empty")
    for i in items:
        value = f"{len(i.extracted)} rows" if isinstance(i.extracted, list) else i.extracted
        print(f"#{i.id:<4} {i.status:9} {Path(i.source_file).name:36} {i.field:22} conf={i.confidence:.2f}  value={value!r}")
        for issue in i.issues:
            print(f"        ! {issue}")
    return 0


def cmd_review(args) -> int:
    queue = ReviewQueue(args.db)
    try:
        if args.set is not None:
            result = queue.correct(args.item_id, args.set, args.reviewer, args.note)
        else:
            result = queue.approve(args.item_id, args.reviewer, args.note)
    except ReviewError as e:
        print(f"rejected: {e}", file=sys.stderr)
        return 2
    print(f"document {result.document_id}: {result.status.value}; still open: {result.fields_needing_review or 'none'}")
    return 0


def cmd_show(args) -> int:
    print(ReviewQueue(args.db).result(args.document_id).model_dump_json(indent=2))
    return 0


def cmd_eval(args) -> int:
    from .evaluate import evaluate

    report = evaluate(Path(args.samples), args.backend, args.threshold)
    if args.json:
        print(json.dumps(report, indent=2, default=str))
        return 0
    for k in ("backend", "threshold", "files", "files_failed", "doc_type_accuracy", "field_accuracy",
              "review_rate", "auto_accept_precision", "errors_caught"):
        print(f"{k:22} {report[k]}")
    for f in report["per_file"]:
        status = f["error"] or ("wrong: " + json.dumps(f["wrong"], default=str) if f["wrong"] else "all fields correct")
        print(f"  {f['file']:40} review={f['routed_to_review'] or '-'}  {status}")
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    from .web import create_app

    uvicorn.run(create_app(args.db, args.backend, args.threshold), host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lendlens", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    def common(p, backend=True):
        p.add_argument("--db", default=DEFAULT_DB, help=f"review queue database (default {DEFAULT_DB})")
        if backend:
            p.add_argument("--backend", choices=BACKENDS, default="auto", help="OCR backend (default auto)")
            p.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD, help="review below this confidence")

    p = sub.add_parser("samples", help="generate synthetic sample documents with ground truth")
    p.add_argument("--out", default="samples")
    p.add_argument("--no-scans", action="store_true", help="skip degraded PNG scans")
    p.set_defaults(func=cmd_samples)

    p = sub.add_parser("process", help="extract documents and enqueue low-confidence fields")
    p.add_argument("paths", nargs="+")
    p.add_argument("--json-out", help="also write each ExtractionResult JSON here")
    common(p)
    p.set_defaults(func=cmd_process)

    p = sub.add_parser("queue", help="list review items")
    p.add_argument("--all", action="store_true", help="include resolved items")
    common(p, backend=False)
    p.set_defaults(func=cmd_queue)

    p = sub.add_parser("review", help="approve or correct a review item")
    p.add_argument("item_id", type=int)
    p.add_argument("--reviewer", required=True)
    p.add_argument("--set", help="corrected value (omit to approve the extracted value)")
    p.add_argument("--note")
    common(p, backend=False)
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("show", help="print a document's current JSON")
    p.add_argument("document_id")
    common(p, backend=False)
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("eval", help="score extraction and review routing against ground truth")
    p.add_argument("samples", nargs="?", default="samples")
    p.add_argument("--json", action="store_true")
    common(p)
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("serve", help="run the review web UI")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    common(p)
    p.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
