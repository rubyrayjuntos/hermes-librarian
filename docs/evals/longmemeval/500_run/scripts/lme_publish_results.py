"""Publish a judged LongMemEval-S run as one per-question file anyone can recompute (free, no model calls).

export     Join a judged file (lme_judged/<ns>.jsonl) with its answer trace (lme_traces/<ns>.jsonl)
           and write artifacts/committed/results/<run_id>.json: a run manifest, one row per question
           and a summary computed from those rows. Rows are built from an ALLOW-LIST of fields
           (ids, labels, numbers, hashes), so no question, answer, hypothesis or turn text can reach
           the file, whatever the inputs hold.
check      Recompute the summary from the rows and compare it with the summary stored in the file,
           and optionally with an existing aggregate (an arm of a sweep JSON such as
           2026-12-08-sprint3-baseline-gpt4o.json). Exit 1 on any mismatch.
summarize  Print the recomputed summary.

  python3 lme_publish_results.py export --namespace tiered_on --run-id 2026-12-08-sprint3-baseline \
      --answer-model anthropic/claude-sonnet-5 --git-sha cbe4869 --machine "Quadro T1000 4 GB"
  python3 lme_publish_results.py check ../artifacts/committed/results/2026-12-08-sprint3-baseline.json \
      --against ../artifacts/committed/2026-12-08-sprint3-baseline-gpt4o.json --arm baseline

Scoring matches scripts/eval_sweep_arms.build_arm_summary: an answer that failed on every attempt
is wrong whatever a judge wrote, and a failed answer with no judged row is still scored.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import sys
from pathlib import Path

SCHEMA = "hermes-memory/lme-per-question/v1"
QUESTION_TYPES = (
    "single-session-user",
    "single-session-assistant",
    "single-session-preference",
    "multi-session",
    "temporal-reasoning",
    "knowledge-update",
)
QID_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,80}$")
BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 20261215
NOT_MEASURED = "not measured yet"

# Every key a published row may carry, with the check its value must pass. Nothing else is copied.
_NUM = (int, float)


def _is_num(v) -> bool:
    return isinstance(v, _NUM) and not isinstance(v, bool) and math.isfinite(v)


def _opt_num(v):
    return v if _is_num(v) else None


def _opt_sha(v):
    return v if isinstance(v, str) and SHA_RE.match(v) else None


ROW_KEYS = (
    "question_id", "question_type", "abstention", "correct", "judge_label", "answer_failed",
    "judge_model", "evidence_session_recall", "evidence_turn_recall", "sessions_injected",
    "spans_injected", "injected_tokens_est", "injected_sha256", "lookup_latency_s",
    "answer_prompt_tokens", "answer_completion_tokens", "answer_cost_usd",
    "judge_prompt_tokens", "judge_completion_tokens", "judge_cost_usd",
)


def build_row(judged: dict | None, trace: dict | None) -> dict:
    """One published row from a judged row and/or a trace row. Allow-list only."""
    src = judged or trace or {}
    qid = src.get("question_id")
    if not isinstance(qid, str) or not QID_RE.match(qid):
        raise ValueError(f"refusing question_id {qid!r}")
    qtype = (judged or {}).get("question_type") or (trace or {}).get("question_type")
    if qtype not in QUESTION_TYPES:
        raise ValueError(f"{qid}: unknown question_type {qtype!r}")
    trace = trace or {}
    judged = judged or {}
    failed = bool(trace.get("answer_failed") or judged.get("answer_failed"))
    label = judged.get("label_correct") if judged else None
    label = bool(label) if isinstance(label, bool) else None
    model = judged.get("judge_model")
    spans = trace.get("spans_injected")
    if not _is_num(spans) and isinstance(trace.get("injected_turn_ids"), list):
        spans = len(trace["injected_turn_ids"])
    return {
        "question_id": qid,
        "question_type": qtype,
        "abstention": qid.endswith("_abs"),
        "correct": bool(label) and not failed,
        "judge_label": label,
        "answer_failed": failed,
        "judge_model": model if isinstance(model, str) and MODEL_RE.match(model) else None,
        "evidence_session_recall": _opt_num(trace.get("evidence_session_recall")),
        "evidence_turn_recall": _opt_num(trace.get("evidence_turn_recall")),
        "sessions_injected": _opt_num(trace.get("sessions_injected")),
        "spans_injected": _opt_num(spans),
        "injected_tokens_est": _opt_num(trace.get("injected_tokens_est")),
        "injected_sha256": _opt_sha(trace.get("injected_sha256")),
        "lookup_latency_s": _opt_num(trace.get("lookup_latency_s")),
        "answer_prompt_tokens": _opt_num(trace.get("prompt_tokens")),
        "answer_completion_tokens": _opt_num(trace.get("completion_tokens")),
        "answer_cost_usd": _opt_num(trace.get("cost_usd")),
        "judge_prompt_tokens": _opt_num(judged.get("prompt_tokens")),
        "judge_completion_tokens": _opt_num(judged.get("completion_tokens")),
        "judge_cost_usd": _opt_num(judged.get("cost_usd")),
    }


def validate_row(row: dict) -> list[str]:
    """Problems with a published row: unknown keys, or a string that is not an id, type, hash or model."""
    qid = row.get("question_id")
    out = []
    if set(row) != set(ROW_KEYS):
        out.append(f"{qid}: keys differ from the allow-list: {sorted(set(row) ^ set(ROW_KEYS))}")
    if not isinstance(qid, str) or not QID_RE.match(qid):
        out.append(f"bad question_id {qid!r}")
    if row.get("question_type") not in QUESTION_TYPES:
        out.append(f"{qid}: bad question_type")
    checks = {"injected_sha256": SHA_RE, "judge_model": MODEL_RE}
    for key, value in row.items():
        if key in ("question_id", "question_type"):
            continue
        if isinstance(value, str) and not (key in checks and checks[key].match(value)):
            out.append(f"{qid}: free text in {key}")
        elif value is not None and not isinstance(value, (bool, int, float, str)):
            out.append(f"{qid}: non-scalar {key}")
    return out


MANIFEST_KEYS = frozenset({
    "run_id", "benchmark", "answer_model", "git_sha", "machine", "namespace", "retrieval_config",
    "note", "longmemeval_repo_commit", "dataset_file", "dataset_sha256", "judge_script_source",
    "judge_script_sha256", "judge_prompt_verified_byte_identical_to_official",
})
MANIFEST_STR_MAX = 120
MANIFEST_LIST_MAX = 16  # e.g. quantity_aggregate_routes in eval_sweep_arms.config_record_from_cfg
LME_S_QUESTIONS = 500


def _short_scalar(value) -> bool:
    if isinstance(value, str):
        return len(value) <= MANIFEST_STR_MAX and "\n" not in value and "\r" not in value
    return value is None or isinstance(value, (bool, int, float))


def validate_manifest(run: dict) -> list[str]:
    """Problems with a run manifest: unknown keys, long or multi-line strings, nested values.

    The manifest is the one part of the file with free-form strings (machine, note, config
    labels), so it is held to known keys and short one-line scalars; retrieval_config may be
    one flat dict of the same, or of short lists of them (route names).
    """
    out = []
    if not isinstance(run, dict):
        return ["manifest is not an object"]
    unknown = sorted(set(run) - MANIFEST_KEYS)
    if unknown:
        out.append(f"manifest keys outside the allow-list: {unknown}")
    for key, value in run.items():
        if key == "retrieval_config" and isinstance(value, dict):
            for k, v in value.items():
                ok_value = _short_scalar(v) or (
                    isinstance(v, list) and len(v) <= MANIFEST_LIST_MAX and all(_short_scalar(x) for x in v)
                )
                if not (isinstance(k, str) and len(k) <= 40 and ok_value):
                    out.append(f"manifest retrieval_config.{str(k)[:40]}: not a short scalar")
        elif not _short_scalar(value):
            out.append(f"manifest {key}: not a short one-line scalar")
    return out


def _unique_ids(rows: list[dict], what: str) -> dict:
    by_id: dict = {}
    for r in rows:
        qid = r.get("question_id")
        if qid in by_id:
            raise ValueError(f"duplicate question_id {qid!r} in {what}")
        by_id[qid] = r
    return by_id


def join_rows(judged_rows: list[dict], trace_rows: list[dict]) -> list[dict]:
    """Scored rows: every judged question, plus failed answers that were never judged.

    A question id that appears twice in either input is an error, never silently collapsed.
    """
    traces = _unique_ids(trace_rows, "the trace")
    judged = _unique_ids(judged_rows, "the judged file")
    ids = set(judged) | {q for q, t in traces.items() if t.get("answer_failed")}
    return [build_row(judged.get(q), traces.get(q)) for q in sorted(ids, key=str)]


def percentile(values, q: float):
    """Nearest-rank percentile, the same rule as scripts/eval_sweep_arms.percentile."""
    vals = sorted(float(v) for v in values)
    if not vals:
        return NOT_MEASURED
    rank = max(1, math.ceil(q / 100.0 * len(vals)))
    return vals[min(rank, len(vals)) - 1]


def _mean(vals):
    vals = [v for v in vals if _is_num(v)]
    return sum(vals) / len(vals) if vals else NOT_MEASURED


def _sum(rows, key):
    vals = [r.get(key) for r in rows]
    if not rows or not all(_is_num(v) for v in vals):
        return NOT_MEASURED
    return sum(vals)


def bootstrap_ci(outcomes: list[bool], *, resamples: int = BOOTSTRAP_RESAMPLES,
                 seed: int = BOOTSTRAP_SEED) -> list[float] | str:
    """Percentile bootstrap 95% interval of the mean of 0/1 outcomes; deterministic under a seed."""
    n = len(outcomes)
    if n == 0:
        return NOT_MEASURED
    rng = random.Random(seed)
    xs = [1 if o else 0 for o in outcomes]
    means = sorted(sum(xs[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    lo = means[int(0.025 * (resamples - 1))]
    hi = means[int(math.ceil(0.975 * (resamples - 1)))]
    return [lo, hi]


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    correct = sum(1 for r in rows if r["correct"])
    by_type = {}
    for t in QUESTION_TYPES:
        sub = [r for r in rows if r["question_type"] == t]
        if sub:
            c = sum(1 for r in sub if r["correct"])
            by_type[t] = {"n": len(sub), "correct": c, "accuracy": c / len(sub)}
    abst = [r for r in rows if r["abstention"]]
    gold = [r["evidence_session_recall"] for r in rows if _is_num(r["evidence_session_recall"])]
    all_in = sum(1 for v in gold if v >= 1.0 - 1e-9)
    lat = [r["lookup_latency_s"] for r in rows if _is_num(r["lookup_latency_s"])]
    return {
        "questions": n,
        "correct": correct,
        "accuracy": correct / n if n else NOT_MEASURED,
        "accuracy_ci95_bootstrap": bootstrap_ci([r["correct"] for r in rows]),
        "by_question_type": by_type,
        "abstention": {
            "n": len(abst),
            "correct": sum(1 for r in abst if r["correct"]),
        },
        "answer_failed": sum(1 for r in rows if r["answer_failed"]),
        "judge_models": sorted({r["judge_model"] for r in rows if r["judge_model"]}),
        "retrieval": {
            "questions_with_gold_sessions": len(gold),
            "gold_sessions_all_injected": all_in if gold else NOT_MEASURED,
            "gold_session_coverage": all_in / len(gold) if gold else NOT_MEASURED,
            "mean_session_recall": _mean(gold),
            "mean_turn_recall": _mean([r["evidence_turn_recall"] for r in rows]),
        },
        "injected": {
            "mean_tokens_est": _mean([r["injected_tokens_est"] for r in rows]),
            "mean_spans": _mean([r["spans_injected"] for r in rows]),
            "mean_sessions": _mean([r["sessions_injected"] for r in rows]),
        },
        "prefetch_latency_s": {"p50": percentile(lat, 50), "p95": percentile(lat, 95)},
        "answer_tokens": {"in": _sum(rows, "answer_prompt_tokens"),
                          "out": _sum(rows, "answer_completion_tokens")},
        "answer_cost_usd": _sum(rows, "answer_cost_usd"),
        "judge_cost_usd": _sum([r for r in rows if r["judge_label"] is not None], "judge_cost_usd"),
    }


def build_document(rows: list[dict], manifest: dict) -> dict:
    return {"schema": SCHEMA, "run": manifest, "summary": summarize(rows), "questions": rows}


def _close(a, b) -> bool:
    if _is_num(a) and _is_num(b):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return a == b


def compare_with_arm(summary: dict, arm: dict) -> list[str]:
    """Mismatches between a recomputed summary and an eval_sweep_arms arm summary."""
    pairs = [
        ("accuracy", summary["accuracy"], arm["accuracy"]["overall"]),
        ("answer_failed", summary["answer_failed"], arm["answer_failed"]),
        ("gold_sessions_all_injected", summary["retrieval"]["gold_sessions_all_injected"],
         arm["retrieval_completeness"]["gold_sessions_all_injected"]),
        ("mean_session_recall", summary["retrieval"]["mean_session_recall"],
         arm["retrieval_completeness"]["mean_session_recall"]),
        ("mean_turn_recall", summary["retrieval"]["mean_turn_recall"],
         arm["retrieval_completeness"]["mean_turn_recall"]),
        ("mean_tokens_est", summary["injected"]["mean_tokens_est"], arm["injected"]["mean_tokens_est"]),
        ("prefetch_p50", summary["prefetch_latency_s"]["p50"], arm["prefetch_latency_s"]["p50"]),
        ("prefetch_p95", summary["prefetch_latency_s"]["p95"], arm["prefetch_latency_s"]["p95"]),
        ("answer_cost_usd", summary["answer_cost_usd"], arm["answer_cost_usd"]),
    ]
    for t, slot in arm["accuracy"]["by_question_type"].items():
        mine = summary["by_question_type"].get(t, {})
        pairs.append((f"{t}.n", mine.get("n"), slot["n"]))
        pairs.append((f"{t}.correct", mine.get("correct"), slot["correct"]))
    return [f"{k}: recomputed {a!r} != published {b!r}" for k, a, b in pairs if not _close(a, b)]


def _load_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        raise SystemExit(f"missing {path}")
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def _dump(doc: dict) -> str:
    return json.dumps(doc, indent=1, sort_keys=False) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export")
    ex.add_argument("--namespace", required=True, help="trace namespace, e.g. tiered_on")
    ex.add_argument("--judged-namespace", help="judged file namespace (default: --namespace)")
    ex.add_argument("--run-id", required=True)
    ex.add_argument("--answer-model", required=True)
    ex.add_argument("--git-sha", required=True)
    ex.add_argument("--machine", default=NOT_MEASURED)
    ex.add_argument("--note", default="")
    ex.add_argument("--out-dir", type=Path)
    ck = sub.add_parser("check")
    ck.add_argument("file", type=Path)
    ck.add_argument("--against", type=Path, help="sweep JSON holding an arm summary")
    ck.add_argument("--arm", default="baseline")
    ck.add_argument("--expect-questions", type=int, default=LME_S_QUESTIONS,
                    help="rows the file must hold (default 500, all of LongMemEval-S); 0 skips")
    sm = sub.add_parser("summarize")
    sm.add_argument("file", type=Path)
    args = ap.parse_args(argv)

    if args.cmd == "export":
        import lme_paths  # local import: check/summarize need no artifact tree

        judged = _load_jsonl(lme_paths.JUDGE_DIR / f"{args.judged_namespace or args.namespace}.jsonl")
        traces = _load_jsonl(lme_paths.TRACE_DIR / f"{args.namespace}.jsonl")
        rows = join_rows(judged, traces)
        cfg = next((t.get("arm_config") for t in traces if isinstance(t.get("arm_config"), dict)), None)
        manifest = {
            "run_id": args.run_id,
            "benchmark": "LongMemEval-S (longmemeval_s_cleaned.json)",
            "answer_model": args.answer_model,
            "git_sha": args.git_sha,
            "machine": args.machine,
            "namespace": args.namespace,
            "retrieval_config": json.loads(json.dumps(cfg)) if cfg else NOT_MEASURED,
            "note": args.note,
        }
        config = json.loads((lme_paths.RUN_DIR / "config.json").read_text())
        for key in ("longmemeval_repo_commit", "dataset_file", "dataset_sha256", "judge_script_source",
                    "judge_script_sha256", "judge_prompt_verified_byte_identical_to_official"):
            manifest[key] = config.get(key, NOT_MEASURED)
        bad = validate_manifest(manifest)
        if bad:
            raise SystemExit("refusing manifest: " + "; ".join(bad))
        out_dir = args.out_dir or lme_paths.ARTIFACT_DIR / "committed" / "results"
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / f"{args.run_id}.json"
        dest.write_text(_dump(build_document(rows, manifest)))
        s = summarize(rows)
        print(f"wrote {dest}: {s['correct']}/{s['questions']} = {s['accuracy']:.3f}")
        return 0

    doc = json.loads(args.file.read_text())
    if doc.get("schema") != SCHEMA:
        print(f"unknown schema {doc.get('schema')!r}")
        return 1
    rows = doc["questions"]
    bad = [p for r in rows for p in validate_row(r)] + validate_manifest(doc.get("run"))
    ids = [r.get("question_id") for r in rows]
    if len(set(ids)) != len(ids):
        bad.append(f"duplicate question ids: {len(ids) - len(set(ids))}")
    if bad:
        print("\n".join(bad[:20]))
        return 1
    recomputed = summarize(rows)
    if args.cmd == "summarize":
        print(json.dumps(recomputed, indent=1))
        return 0
    problems = []
    if args.expect_questions and len(rows) != args.expect_questions:
        problems.append(f"partial file: {len(rows)} rows, expected {args.expect_questions}")
    if json.loads(json.dumps(recomputed)) != doc["summary"]:
        problems.append("stored summary differs from the summary recomputed from the rows")
    if args.against:
        report = json.loads(args.against.read_text())
        arm = next((a for a in report.get("arms", []) if a.get("arm") == args.arm), None)
        if arm is None:
            problems.append(f"no arm {args.arm!r} in {args.against.name}")
        else:
            problems += compare_with_arm(recomputed, arm)
    for p in problems:
        print(p)
    if not problems:
        print(f"ok: {recomputed['correct']}/{recomputed['questions']} recomputed from rows")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
