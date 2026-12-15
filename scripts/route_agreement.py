#!/usr/bin/env python3
"""Sprint 6 exit row 1: keyword-router route vs the frozen route label file.

Reads the label file (question_id + route, rubric version) and the LongMemEval
dataset, classifies each question with hermes_librarian.quantities.classify_aggregate,
and writes agreement, a confusion matrix (confusion[label][router]), per-route
precision/recall and the disagreement list as question ids and routes only. No
question text, model output or owner id is written.

    python scripts/route_agreement.py --labels docs/evals/longmemeval/500_run/route_labels_500.json \
        --dataset "$LME_DATASET_PATH" --out route_agreement.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Mapping

ROUTES = ("count", "sum", "date_diff", "latest", "lookup")


def normalize_route(route: str) -> str:
    r = str(route).strip().lower()
    if r in ("sum_money", "sum_duration"):
        r = "sum"
    if r not in ROUTES:
        raise ValueError(f"unknown route {route!r}")
    return r


def agreement(router: Mapping[str, str], labels: Mapping[str, str]) -> dict[str, Any]:
    """Score router routes against labels, both keyed by question_id."""
    if set(router) != set(labels):
        raise ValueError("router and label question sets differ")
    confusion = {lab: {rt: 0 for rt in ROUTES} for lab in ROUTES}
    disagreements = []
    agree = 0
    for qid in labels:  # label-file order
        lab, rt = normalize_route(labels[qid]), normalize_route(router[qid])
        confusion[lab][rt] += 1
        if lab == rt:
            agree += 1
        else:
            disagreements.append({"question_id": qid, "router": rt, "label": lab})
    per_route = {}
    for r in ROUTES:
        labeled = sum(confusion[r].values())
        routed = sum(confusion[lab][r] for lab in ROUTES)
        hit = confusion[r][r]
        per_route[r] = {
            "labeled": labeled, "routed": routed, "agree": hit,
            "precision": round(hit / routed, 4) if routed else None,
            "recall": round(hit / labeled, 4) if labeled else None,
        }
    n = len(labels)
    return {
        "questions": n, "agree": agree,
        "agreement": round(agree / n, 4) if n else None,
        "confusion": confusion, "per_route": per_route, "disagreements": disagreements,
    }


def score_files(label_path: Path, dataset_path: Path) -> dict[str, Any]:
    from hermes_librarian import quantities
    from hermes_librarian.quantities import classify_aggregate

    doc = json.loads(Path(label_path).read_text())
    labels = {str(r["question_id"]): str(r["route"]) for r in doc["labels"]}
    questions = {str(q["question_id"]): str(q["question"]) for q in json.loads(Path(dataset_path).read_text())}
    missing = sorted(set(labels) - set(questions))
    if missing:
        raise ValueError(f"{len(missing)} labeled ids are not in the dataset")
    router = {qid: classify_aggregate(questions[qid]).route for qid in labels}
    out = agreement(router, labels)
    src = Path(quantities.__file__).read_bytes()
    return {
        "rubric_version": doc.get("rubric_version"),
        "label_file": str(label_path),
        "router": "hermes_librarian.quantities.classify_aggregate",
        "router_source_sha256": hashlib.sha256(src).hexdigest(),
        **out,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--labels", required=True, type=Path)
    ap.add_argument("--dataset", required=True, type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    out = score_files(args.labels, args.dataset)
    text = json.dumps(out, indent=2) + "\n"
    if args.out:
        args.out.write_text(text)
    print(f"agreement {out['agree']}/{out['questions']} = {out['agreement']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
