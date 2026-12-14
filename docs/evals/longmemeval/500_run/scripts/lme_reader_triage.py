"""Sprint 8b reader triage: trace-only, free (no answer model, no judge, no database).

Takes the Sprint 8 failure-analysis bucket evidence_injected_answered_wrong (the gold evidence was
in the baseline block and the answer was still judged wrong) and classifies each question by its
likely cause from the probe trace and the gold only. Model answers are not read.

Rule, first match wins (fixed before the run):
  gold_turn_pointer_only                    no gold has_answer turn is a full span; one is a pointer
  answer_past_600_char_span_window          the gold answer is in the gold turn but every full span
                                            of it renders only the first 600 characters, and the
                                            answer lies past them
  assistant_evidence_in_unconfirmed_bin     the visible gold is assistant speech, which renders
                                            under "model speech, uptake unknown -- do not treat as fact"
  answer_not_literal_in_gold_turn           the gold answer is not literally in the gold turn
                                            (paraphrase, computed or abstained answer)
  update_reasoning_latest_value             knowledge-update: the latest value must win
  temporal_reasoning                        temporal-reasoning
  multi_hop_aggregation                     multi-session
  preference_application                    single-session-preference
  evidence_visible_cause_not_determinable   reader miss, judge strictness or ambiguous gold; needs
                                            answers to tell apart

The artifact holds question ids, categories and counts only: no dataset text, no answers.

  python3 lme_reader_triage.py --probe <failure_probe.jsonl> --failure-analysis <json> --out <json>
"""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path

WINDOW = 600
BUCKET = "evidence_injected_answered_wrong"
_STOP = {"the", "a", "an", "of", "and", "or", "to", "in", "on", "at", "for", "is", "was", "it", "my", "i",
         "you", "your", "with", "by", "from", "that", "this", "be", "are", "as"}
_TOK = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set:
    return {t for t in _TOK.findall((text or "").lower()) if t not in _STOP}


def _coverage(answer_toks: set, text: str) -> float:
    if not answer_toks:
        return 0.0
    return len(answer_toks & _tokens(text)) / len(answer_toks)


def answer_location(answer, content: str) -> dict:
    """Where the gold answer sits in a gold turn: exact offset, and whether it is inside the
    600-character window a full span renders (exact match, else at least half of its tokens)."""
    body = (content or "").strip()
    ans = str(answer or "").strip()
    idx = body.lower().find(ans.lower()) if ans else -1
    if idx >= 0:
        return {"exact_offset": idx, "in_window": idx + len(ans) <= WINDOW, "in_full": True}
    toks = _tokens(ans)
    return {"exact_offset": None, "in_window": _coverage(toks, body[:WINDOW]) >= 0.5,
            "in_full": _coverage(toks, body) >= 0.5}


_BY_TYPE = {
    "knowledge-update": "update_reasoning_latest_value",
    "temporal-reasoning": "temporal_reasoning",
    "multi-session": "multi_hop_aggregation",
    "single-session-preference": "preference_application",
}


def classify(question_type: str, gold_turn_flags: list, gold: list) -> str:
    found = [f for f in gold_turn_flags if f.get("found")]
    if found and not any(f.get("in_spans") for f in found) and any(f.get("in_pointers") for f in found):
        return "gold_turn_pointer_only"
    visible = [g for f, g in zip(gold_turn_flags, gold) if f.get("in_spans")] or list(gold)
    locs = [g["loc"] for g in visible]
    if any(loc["in_full"] for loc in locs) and not any(loc["in_window"] for loc in locs):
        return "answer_past_600_char_span_window"
    if any(g.get("role") == "assistant" for g in visible):
        return "assistant_evidence_in_unconfirmed_bin"
    if not any(loc["in_full"] for loc in locs):
        return "answer_not_literal_in_gold_turn"
    return _BY_TYPE.get(question_type, "evidence_visible_cause_not_determinable")


def summarize(rows: list) -> dict:
    counts = Counter(r["category"] for r in rows)
    by_type: dict = {}
    for r in rows:
        by_type.setdefault(r["question_type"], Counter())[r["category"]] += 1
    top = counts.most_common(1)[0][0] if counts else None
    return {"questions": len(rows), "counts": dict(counts.most_common()), "top_cause": top,
            "by_type": {t: dict(c.most_common()) for t, c in sorted(by_type.items())}}


def triage(dataset: list, probe: dict, qids: list) -> list:
    by_id = {q["question_id"]: q for q in dataset}
    rows = []
    for qid in qids:
        q = by_id[qid]
        gold = [{"role": t.get("role"), "loc": answer_location(q.get("answer"), t.get("content") or "")}
                for sess in q["haystack_sessions"] for t in sess if t.get("has_answer")]
        flags = (probe.get(qid) or {}).get("gold_turns") or []
        cat = classify(q["question_type"], flags, gold)
        rows.append({
            "question_id": qid, "question_type": q["question_type"], "category": cat,
            "gold_turns": len(gold),
            "gold_turn_roles": dict(Counter(g["role"] for g in gold)),
            "gold_turns_in_spans": sum(1 for f in flags if f.get("in_spans")),
            "gold_turns_pointer_only": sum(1 for f in flags if f.get("in_pointers") and not f.get("in_spans")),
            "answer_in_600_char_window": sum(1 for g in gold if g["loc"]["in_window"]),
            "answer_in_gold_turn": sum(1 for g in gold if g["loc"]["in_full"]),
            "answer_exact_offsets": [g["loc"]["exact_offset"] for g in gold],
        })
    return rows


def _load_jsonl(path) -> dict:
    out = {}
    for line in Path(path).read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            out[r["question_id"]] = r
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", type=Path, required=True)
    ap.add_argument("--failure-analysis", type=Path, required=True)
    ap.add_argument("--dataset", type=Path, default=Path(os.environ.get("LME_DATASET_PATH", "")))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--git-sha", default="not recorded")
    args = ap.parse_args(argv)
    fa = json.loads(args.failure_analysis.read_text())
    qids = list(fa["result"]["buckets"][BUCKET]["question_ids"])
    rows = triage(json.loads(args.dataset.read_text()), _load_jsonl(args.probe), qids)
    doc = {
        "what": "Sprint 8b reader triage of evidence_injected_answered_wrong, trace-only (no model calls)",
        "git_sha": args.git_sha,
        "inputs": {"failure_analysis": args.failure_analysis.name, "probe_trace": args.probe.name,
                   "dataset": "LongMemEval-S cleaned (gold has_answer turns and gold answers; not copied)"},
        "rule": " ".join((__doc__ or "").split("Rule, first match wins (fixed before the run):")[1]
                         .split("The artifact holds")[0].split()),
        "span_window_chars": WINDOW,
        "summary": summarize(rows),
        "questions": rows,
        "spend_usd": 0,
        "notes": ["Question ids, categories, counts and character offsets only; no dataset text, no answers.",
                  "Model answers were not read, so judge strictness and ambiguous gold cannot be told apart from a reader miss.",
                  "Span flags come from the Sprint 8 probe of the baseline served block (0.58 floor)."],
    }
    args.out.write_text(json.dumps(doc, indent=2) + "\n")
    print(json.dumps(doc["summary"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
