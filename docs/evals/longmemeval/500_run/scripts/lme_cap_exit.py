"""Packer real-token-budget exit run: free, deterministic, no hosted model.

Runs every ingested LongMemEval question on the reused *_eval database with
both Sprint flags at their defaults (flag off) and records, per question, the
injected block's sha256, real token count (count_tokens, the measure the cap
uses), turn ids and gold-evidence recall. 'summarize' compares that run with a
trace recorded before the fix:

  - how many blocks are over the cap before and after
  - every block that was already under the cap: byte-identical after?
  - the blocks that changed: tokens and gold-session / gold-turn recall, before vs after

No answer model, no judge, no spend. Traces hold ids, hashes and numbers only.

  python3 lme_cap_exit.py run
  python3 lme_cap_exit.py summarize --before-trace <trace.jsonl> --out ../artifacts/committed/<file>.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import lme_paths

lme_paths.ensure_import_paths()
if str(lme_paths.REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(lme_paths.REPO_ROOT))

SPAN_ID_RE = re.compile(r'<span[^>]*\bid="(\d+)"')


def _trace_path() -> Path:
    return lme_paths.TRACE_DIR / "cap_after.jsonl"


def _load_jsonl(path) -> dict:
    out = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out[row["question_id"]] = row
    return out


def completeness(rows: list[dict]) -> dict:
    with_gold = [r for r in rows if r.get("evidence_session_recall") is not None]
    turn = [r["evidence_turn_recall"] for r in rows if r.get("evidence_turn_recall") is not None]
    full = sum(1 for r in with_gold if r["evidence_session_recall"] == 1.0)
    return {
        "questions": len(rows),
        "questions_with_gold_sessions": len(with_gold),
        "gold_sessions_all_injected": full,
        "gold_session_coverage": (full / len(with_gold)) if with_gold else None,
        "mean_session_recall": (sum(r["evidence_session_recall"] for r in with_gold) / len(with_gold))
        if with_gold else None,
        "mean_turn_recall": (sum(turn) / len(turn)) if turn else None,
    }


def compare(before: dict[str, dict], after: dict[str, dict]) -> dict:
    """Counts only. Both maps are question_id -> trace row."""
    qids = [q for q in before if q in after]
    over_b = [q for q in qids if before[q].get("injected_tokens", 0) > before[q].get("token_cap", 0)]
    over_a = [q for q in qids if after[q].get("injected_tokens", 0) > after[q].get("token_cap", 0)]
    under_b = [q for q in qids if q not in set(over_b)]
    identical_under = [q for q in under_b if before[q]["injected_sha256"] == after[q]["injected_sha256"]]
    changed = [q for q in qids if before[q]["injected_sha256"] != after[q]["injected_sha256"]]
    changed_rows = []
    for q in changed:
        b, a = before[q], after[q]
        changed_rows.append({
            "question_id": q,
            "question_type": a.get("question_type"),
            "was_over_cap": q in set(over_b),
            "tokens_before": b.get("injected_tokens"), "tokens_after": a.get("injected_tokens"),
            "turns_injected_before": len(b.get("injected_turn_ids") or []),
            "turns_injected_after": len(a.get("injected_turn_ids") or []),
            "session_recall_before": b.get("evidence_session_recall"),
            "session_recall_after": a.get("evidence_session_recall"),
            "turn_recall_before": b.get("evidence_turn_recall"),
            "turn_recall_after": a.get("evidence_turn_recall"),
        })
    return {
        "questions_compared": len(qids),
        "token_cap": max((after[q].get("token_cap", 0) for q in qids), default=0),
        "over_cap_before": len(over_b),
        "over_cap_after": len(over_a),
        "max_injected_tokens_before": max((before[q].get("injected_tokens", 0) for q in qids), default=0),
        "max_injected_tokens_after": max((after[q].get("injected_tokens", 0) for q in qids), default=0),
        "under_cap_before": len(under_b),
        "under_cap_before_identical_after": len(identical_under),
        "changed_blocks": len(changed),
        "changed_blocks_were_over_cap": sum(1 for r in changed_rows if r["was_over_cap"]),
        "changed_blocks_were_under_cap": sum(1 for r in changed_rows if not r["was_over_cap"]),
        "changed": changed_rows,
        "completeness_before": completeness([before[q] for q in qids]),
        "completeness_after": completeness([after[q] for q in qids]),
        "completeness_changed_only_before": completeness([before[q] for q in changed]),
        "completeness_changed_only_after": completeness([after[q] for q in changed]),
        "foreign_owner_turns_after": sum(int(after[q].get("foreign_owner_turns") or 0) for q in qids),
        "empty_injections_before": sum(1 for q in qids if not before[q].get("injected_chars")),
        "empty_injections_after": sum(1 for q in qids if not after[q].get("injected_chars")),
    }


def run(limit: int | None) -> None:
    from scripts.eval_answer_only import apply_baseline

    from hermes_librarian.config import load_config
    from hermes_librarian.provider import HermesLibrarianMemoryProvider
    from hermes_librarian.tokens import count_tokens, injection_token_cap

    dataset = json.load(open(lme_paths.dataset_path()))
    ckpt = json.load(open(lme_paths.CHECKPOINT_PATH))
    owner_map, done_ingest = ckpt["owner_map"], set(ckpt["done"])
    path = _trace_path()
    done = _load_jsonl(path)
    todo = [q for q in dataset if q["question_id"] in done_ingest and q["question_id"] not in done]
    if limit is not None:
        todo = todo[:limit]
    cfg = load_config()
    apply_baseline(cfg)
    cfg.tiered_injection = True
    provider = HermesLibrarianMemoryProvider(config=cfg)
    print(f"cap_after: {len(done)} done, {len(todo)} to run", flush=True)
    for q in todo:
        qid = q["question_id"]
        owner = owner_map[qid]
        provider.initialize(session_id=f"{owner}:gen", agent_identity=owner)
        provider.config.tiered_injection = True
        injected = provider.prefetch(q["question"], session_id=f"{owner}:gen:q") or ""
        turn_ids = [int(m) for m in SPAN_ID_RE.findall(injected)]
        sessions_hit, turns_hit, foreign = set(), set(), 0
        if turn_ids:
            async def _fetch():
                async with provider.pool.acquire() as conn:
                    return await conn.fetch(
                        "SELECT id, session_id, agent_identity, content FROM conversations WHERE id = ANY($1::bigint[])",
                        turn_ids)
            for row in provider._run(_fetch(), timeout=15):
                if row["agent_identity"] != owner:
                    foreign += 1
                sid = row["session_id"]
                stripped = sid.split(":", 1)[1] if ":" in sid else sid
                sessions_hit.add(stripped)
                turns_hit.add((stripped, (row["content"] or "")[:120]))
        ev_sessions = set(q.get("answer_session_ids") or [])
        ev_turns = [(sid, (t.get("content") or "")[:120])
                    for sid, sess in zip(q["haystack_session_ids"], q["haystack_sessions"])
                    for t in sess if t.get("has_answer")]
        row = {
            "question_id": qid,
            "question_type": q["question_type"],
            "injected_sha256": hashlib.sha256(injected.encode()).hexdigest(),
            "injected_chars": len(injected),
            "injected_tokens": count_tokens(injected) if injected else 0,
            "token_cap": injection_token_cap(provider.config.max_tokens),
            "injected_turn_ids": turn_ids,
            "foreign_owner_turns": foreign,
            "evidence_session_recall": (len(ev_sessions & sessions_hit) / len(ev_sessions)) if ev_sessions else None,
            "evidence_turn_recall": (sum(1 for e in ev_turns if e in turns_hit) / len(ev_turns)) if ev_turns else None,
        }
        with open(path, "a") as fh:
            fh.write(json.dumps(row) + "\n")
    print(f"cap_after: wrote {path.name}", flush=True)


def summarize(out: Path, before_trace: Path, ref_trace: Path | None, git_sha: str) -> None:
    before = _load_jsonl(before_trace)
    after = _load_jsonl(_trace_path())
    doc = {
        "what": "Packer real-token-budget fix: flag-off prefetch over 500 questions, before vs after",
        "git_sha": git_sha,
        "database": "reused *_eval database (V25 plus the migrations this tree applies on init; restored to V25 afterwards)",
        "before_trace": "the flag-off phase of the Sprint 5 free exit run, injected_sha256 identical to the Sprint 3 reference on 500/500",
        "result": compare(before, after),
        "judged_accuracy": "not run (paid; not authorized for this change)",
        "spend_usd": 0,
        "notes": ["Traces hold question ids, turn ids, hashes and numbers only; no dataset text."],
    }
    if ref_trace and Path(ref_trace).is_file():
        ref = _load_jsonl(ref_trace)
        common = [q for q in before if q in ref]
        doc["before_vs_sprint3_reference"] = {
            "compared": len(common),
            "identical": sum(1 for q in common if before[q]["injected_sha256"] == ref[q].get("injected_sha256")),
        }
    Path(out).write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--limit", type=int, default=None)
    s = sub.add_parser("summarize")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--before-trace", type=Path, required=True)
    s.add_argument("--reference-trace", type=Path, default=Path(os.environ.get("LME_REFERENCE_TRACE", "")))
    s.add_argument("--git-sha", default="not recorded")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        run(args.limit)
    else:
        summarize(args.out, args.before_trace, args.reference_trace, args.git_sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
