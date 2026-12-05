"""Score extraction against the synthetic ground truth.

The numbers that matter for a HITL system are not just accuracy but whether
confidence routing works: every wrong value should land in the review queue
(``errors_caught``), and the auto-accepted values should be right
(``auto_accept_precision``) without sending everything to a human
(``review_rate``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .pipeline import process_file
from .schemas import ExtractionResult, FieldStatus


@dataclass
class FileScore:
    file: str
    doc_type_ok: bool
    fields: dict[str, dict] = field(default_factory=dict)  # name -> {correct, routed_to_review, confidence}
    error: str | None = None


def _norm(value):
    if isinstance(value, str):
        return " ".join(value.split()).upper()
    if isinstance(value, list):
        return [_norm(v) for v in value]
    if isinstance(value, dict):
        return {k: _norm(v) for k, v in value.items()}
    return value


def score_result(result: ExtractionResult, truth: dict) -> FileScore:
    score = FileScore(file=Path(result.source_file).name, doc_type_ok=result.document.doc_type.value == truth["doc_type"])
    if not score.doc_type_ok:
        return score
    dumped = result.document.model_dump(mode="json")
    for name, expected in truth["fields"].items():
        got = dumped[name]["value"]
        score.fields[name] = {
            "correct": _norm(got) == _norm(expected),
            "routed_to_review": dumped[name]["status"] == FieldStatus.NEEDS_REVIEW.value,
            "confidence": dumped[name]["confidence"],
            "got": got if name != "transactions" else (len(got) if got else None),
            "expected": expected if name != "transactions" else len(expected),
        }
    return score


def evaluate(samples_dir: Path, backend: str, threshold: float) -> dict:
    truth_dir = samples_dir / "truth"
    scores = []
    for truth_file in sorted(truth_dir.glob("*.json")):
        truth = json.loads(truth_file.read_text())
        doc = next((p for p in samples_dir.glob(f"{truth_file.stem}.*") if p.is_file()), None)
        if doc is None:
            continue
        try:
            result = process_file(doc, backend=backend, threshold=threshold)
            scores.append(score_result(result, truth))
        except Exception as e:  # report and keep going: one unreadable file shouldn't stop the run
            scores.append(FileScore(file=doc.name, doc_type_ok=False, error=f"{type(e).__name__}: {e}"))

    all_fields = [f for s in scores for f in s.fields.values()]
    wrong = [f for f in all_fields if not f["correct"]]
    auto = [f for f in all_fields if not f["routed_to_review"]]
    return {
        "backend": backend,
        "threshold": threshold,
        "files": len(scores),
        "files_failed": sum(1 for s in scores if s.error),
        "doc_type_accuracy": _ratio(sum(s.doc_type_ok for s in scores), len(scores)),
        "field_accuracy": _ratio(len(all_fields) - len(wrong), len(all_fields)),
        "review_rate": _ratio(len(all_fields) - len(auto), len(all_fields)),
        "auto_accept_precision": _ratio(sum(f["correct"] for f in auto), len(auto)),
        "errors_caught": _ratio(sum(f["routed_to_review"] for f in wrong), len(wrong)),
        "per_file": [
            {
                "file": s.file,
                "error": s.error,
                "doc_type_ok": s.doc_type_ok,
                "wrong": {k: {"got": v["got"], "expected": v["expected"]} for k, v in s.fields.items() if not v["correct"]},
                "routed_to_review": [k for k, v in s.fields.items() if v["routed_to_review"]],
            }
            for s in scores
        ],
    }


def _ratio(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None
