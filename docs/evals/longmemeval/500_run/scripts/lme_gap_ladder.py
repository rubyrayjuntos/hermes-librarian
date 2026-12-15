"""Gap ladder: where hermes-memory's LongMemEval-S gap comes from, one architecture decision per rung.

Every rung answers the same 500 questions and is judged by the same official judge
(gpt-4o-2024-08-06, LongMemEval's prompt). Each rung changes one thing against another rung, so each
difference is attributable to one decision. The rungs and the decomposition are fixed here (RUNGS,
DECOMPOSITION) before any run; see docs/superpowers/specs/2026-12-15-gap-ladder-design.md.

  no_memory      question only (LongMemEval's no-retrieval template)       -> what memory is worth
  main           today's main prefetch block (recall-first, match window) -> the product as shipped
  cap_4000       main with the injection cap raised to 4000 tokens        -> the ~1k-token budget decision
  oracle         the question's gold sessions, in full                     -> retrieval + block format headroom
  main_gpt4o     main's exact blocks, gpt-4o reader                       -> reader choice; comparable with
  oracle_gpt4o   oracle's exact context, gpt-4o reader                       published gpt-4o-reader systems
  span_w400_f8   experiment, not a ladder rung: 8 full spans at 400 chars, same 1080 cap

main, main_gpt4o and span_w400_f8 must reproduce their free retrieval traces (span_width_base.jsonl,
span_width_w400_f8.jsonl) byte for byte: a differing block stops the run before that question is sent.

LLM calls at ingest are not a rung: building an LLM extractor is out of scope, so that row is an
external estimate, labelled as such (EXTERNAL).

Spending is opt-in per command: 'answer' and 'judge' refuse without --confirm-spend, and each rung
has its own ledger and --max-usd cap (a hit stops cleanly; rerun resumes).

  python3 lme_gap_ladder.py plan                                   # free: estimated cost per rung
  python3 lme_gap_ladder.py answer --rung main --max-usd 4 --confirm-spend
  python3 lme_gap_ladder.py judge  --rung main --max-usd 1 --confirm-spend
  python3 lme_gap_ladder.py summarize --out ../artifacts/committed/<date>-gap-ladder.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from pathlib import Path

import lme_paths

lme_paths.ensure_import_paths()
if str(lme_paths.REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(lme_paths.REPO_ROOT))

SONNET = "anthropic/claude-sonnet-5"  # the Sprint 3 baseline reader (lme_openrouter_client.ANSWER_MODEL)
GPT4O = "openai/gpt-4o-2024-08-06"  # the reader most published LongMemEval-S figures use
JUDGE = "openai/gpt-4o-2024-08-06"  # the official LongMemEval judge, every rung
GEN_LENGTH = 500  # same as lme_generate / lme_generate_tiered
# USD per token (input, output), for the spend-cap estimate only; ledgers record the API-reported cost.
PRICES = {SONNET: (2.00e-6, 10.00e-6), GPT4O: (2.50e-6, 10.00e-6)}
TYPICAL_OUTPUT_TOKENS = 200  # plan estimate; the cap estimate uses GEN_LENGTH

HISTORY_TEMPLATE = (  # verbatim from lme_generate.py / lme_generate_tiered.py
    "I will give you several history chats between you and a user. "
    "Please answer the question based on the relevant chat history.\n\n\n"
    "History Chats:\n\n{}\n\nCurrent Date: {}\nQuestion: {}\nAnswer:"
)
NO_RETRIEVAL_TEMPLATE = "{}"  # lme_generate.py's no_memory template

RUNGS: dict[str, dict] = {
    "no_memory": {"context": "none", "reader": SONNET},
    # main, cap_4000 and main_gpt4o are pinned to the rendering main had when the ladder ran (4 spans of 600),
    # so a later default change cannot alter their blocks (the reference-trace guard checks it).
    "main": {"context": "hermes", "arm": "baseline", "reader": SONNET, "span": {"width": 600, "full_span_cap": 4}},
    "cap_4000": {"context": "hermes", "arm": "cap_4000", "reader": SONNET, "span": {"width": 600, "full_span_cap": 4}},
    "oracle": {"context": "oracle", "reader": SONNET},
    "main_gpt4o": {"context": "hermes", "arm": "baseline", "reader": GPT4O, "same_context_as": "main",
                   "span": {"width": 600, "full_span_cap": 4}},
    "oracle_gpt4o": {"context": "oracle", "reader": GPT4O, "same_context_as": "oracle"},
    # Experiment, not a ladder decision (Ray, 2026-12-15): 8 full spans at 400 characters, which passed every
    # retrieval check except the lost-answer proxy (6 lost, 36 gained; 2026-12-15-span-width-exit.json).
    "span_w400_f8": {"context": "hermes", "arm": "baseline", "reader": SONNET,
                     "span": {"width": 400, "full_span_cap": 8}, "reference_trace": "span_width_w400_f8.jsonl"},
    # The span experiment's exact blocks with a gpt-4o reader: the like-for-like number next to Zep and Mastra.
    "span_w400_f8_gpt4o": {"context": "hermes", "arm": "baseline", "reader": GPT4O, "same_context_as": "span_w400_f8",
                           "span": {"width": 400, "full_span_cap": 8}, "reference_trace": "span_width_w400_f8.jsonl"},
    # Experiment: span_w400_f8 plus the built-but-off quantity aggregate (roadmap item 5). A question whose
    # block is byte-identical to span_w400_f8's reuses that answer and verdict (derived, no API call).
    "stack_w400_f8_qa": {"context": "hermes", "arm": "baseline", "reader": SONNET,
                         "span": {"width": 400, "full_span_cap": 8}, "flags": {"quantity_aggregate": True},
                         "reuse_from": "span_w400_f8"},
}
for _r in ("main", "main_gpt4o"):  # their blocks must equal the measured span-width base, byte for byte
    RUNGS[_r]["reference_trace"] = "span_width_base.jsonl"

# (name, rung, minus rung, the decision it measures). Paired on the same questions.
DECOMPOSITION: list[tuple[str, str, str, str]] = [
    ("memory_value", "main", "no_memory", "what hermes-memory's block adds over no memory"),
    ("token_budget", "cap_4000", "main", "the ~1k-token injection cap (1080) vs 4000"),
    ("retrieval_and_format_headroom", "oracle", "main",
     "everything between the gold sessions and the shipped block: retrieval, packing, rendering, budget"),
    ("reader_on_hermes_blocks", "main_gpt4o", "main", "gpt-4o instead of Sonnet 5 on the same blocks"),
    ("reader_on_oracle", "oracle_gpt4o", "oracle", "gpt-4o instead of Sonnet 5 on the same gold sessions"),
    ("span_w400_f8_vs_main", "span_w400_f8", "main",
     "experiment: 8 full spans at 400 characters vs main's 4 at 600, same 1080 cap"),
    ("reader_on_w400_f8_blocks", "span_w400_f8_gpt4o", "span_w400_f8", "gpt-4o instead of Sonnet 5 on 8 spans of 400"),
    ("quantity_aggregate_on_w400_f8", "stack_w400_f8_qa", "span_w400_f8",
     "experiment: the SQL quantity aggregate (roadmap item 5) switched on, on top of 8 spans at 400"),
]

# Output-limit check (2026-12-15). On OpenRouter, Sonnet 5 thinks by default (adaptive reasoning) and about 1 in
# 10 Sonnet answers used all GEN_LENGTH=500 output tokens, some with an empty reply; gpt-4o never came close.
# An *_uncut rung keeps every answer of its base rung that finished under the limit (derived, no call) and
# re-answers only the capped or empty ones with UNCUT_MAX_TOKENS, on the same block (checked by SHA-256).
UNCUT_MAX_TOKENS = 4000
for _base in ("main", "span_w400_f8"):
    RUNGS[f"{_base}_uncut"] = {**{k: v for k, v in RUNGS[_base].items()
                                  if k not in ("reference_trace", "reuse_from", "same_context_as")},
                               "max_tokens": UNCUT_MAX_TOKENS, "uncut_of": _base}
DECOMPOSITION += [
    ("output_limit_on_main", "main_uncut", "main", "Sonnet answers capped at 500 output tokens vs re-answered at 4000"),
    ("span_w400_f8_vs_main_uncut", "span_w400_f8_uncut", "main_uncut",
     "the span-width experiment with neither side capped at 500 output tokens"),
    ("output_limit_on_w400_f8", "span_w400_f8_uncut", "span_w400_f8",
     "Sonnet answers on 8 spans of 400 capped at 500 output tokens vs re-answered at 4000"),
    ("reader_on_w400_f8_blocks_uncut", "span_w400_f8_gpt4o", "span_w400_f8_uncut",
     "gpt-4o instead of Sonnet 5 on 8 spans of 400, Sonnet not capped at 500 output tokens"),
]


def output_capped(row: dict) -> bool:
    """An answer that may have been cut by the output limit: failed, empty, or at the limit."""
    return bool(row.get("answer_failed")) or not str(row.get("hypothesis") or "").strip() or \
        int(row.get("completion_tokens") or 0) >= int(row.get("max_tokens") or GEN_LENGTH)


# Ray's OpenRouter credit for this testing (2026-12-15). The runner stops before the ladder's ledgers
# (answers and judging, all rungs) would pass BUDGET_USD - MARGIN_USD, so the credit never runs dry
# mid-call (an exhausted key would record failed answers as wrong).
BUDGET_USD = 14.92
MARGIN_USD = 0.50

# Run order = priority. Questions: None = all 500; a number = a fixed stratified subset (subset_ids), nested,
# so a later, larger run extends a smaller one. Paired deltas use the questions both rungs judged.
SCHEDULE: list[tuple[str, int | None]] = [
    ("main", None),               # today's main, Sonnet: the current headline number
    ("main_gpt4o", None),         # like for like with Zep and Mastra (gpt-4o reader)
    ("span_w400_f8", None),       # the span-width decision
    ("stack_w400_f8_qa", None),   # quantity aggregate on top; mostly derived, so cheap
    ("no_memory", None),          # what memory is worth
    ("oracle", 200),              # retrieval and format headroom (long contexts: subset)
    ("cap_4000", 200),            # the token-budget decision (4x context: subset)
    ("oracle_gpt4o", 200),        # reader effect on gold sessions; first to be cut
]

# Published figures, not measured here. Each one names its source; none is a hermes-memory number.
EXTERNAL = {
    "zep_gpt4o_reader": {"accuracy": 0.712, "reader": "gpt-4o", "source": "https://arxiv.org/abs/2501.13956",
                         "status": "self-reported"},
    "mastra_rag_top20_gpt4o_reader": {"accuracy": 0.8005, "reader": "gpt-4o", "ingest_llm_calls": 0,
                                      "source": "https://mastra.ai/research/observational-memory",
                                      "status": "self-reported"},
    "mastra_observational_memory_gpt4o_reader": {"accuracy": 0.8423, "reader": "gpt-4o", "ingest_llm_calls": "yes",
                                                 "source": "https://mastra.ai/research/observational-memory",
                                                 "status": "self-reported"},
    "ingest_llm_estimate": {"delta": 0.0418,
                            "derivation": "Mastra observational memory minus Mastra RAG top-20, same gpt-4o reader "
                                          "and judge (0.8423 - 0.8005); a different system, so an estimate of what "
                                          "LLM calls at ingest buy, not a hermes-memory measurement",
                            "status": "external estimate"},
}


def subset_ids(dataset: list[dict], n: int | None) -> set[str]:
    """A deterministic, type-stratified, nested subset of n question ids (all when n is None).

    Each question gets its quantile inside its type (by a SHA-256 rank); taking the n lowest quantiles
    keeps every type near its share, and subset(n) is inside subset(m) for n <= m."""
    if n is None or n >= len(dataset):
        return {q["question_id"] for q in dataset}
    by_type: dict = {}
    for q in dataset:
        by_type.setdefault(q.get("question_type") or "unknown", []).append(q["question_id"])
    keyed = []
    for ids in by_type.values():
        ranked = sorted(ids, key=lambda i: hashlib.sha256(f"ladder:{i}".encode()).hexdigest())
        keyed += [((r + 0.5) / len(ranked), hashlib.sha256(f"ladder:{i}".encode()).hexdigest(), i)
                  for r, i in enumerate(ranked)]
    return {i for _k, _h, i in sorted(keyed)[:max(0, int(n))]}


def ladder_spend() -> float:
    """Dollars recorded so far by every ladder ledger (answers and judging, all rungs)."""
    total = 0.0
    if lme_paths.LEDGER_DIR.is_dir():
        for path in lme_paths.LEDGER_DIR.glob("*.json"):
            if path.stem.startswith(("ladder_", "judge_ladder_")):
                total += float(json.loads(path.read_text()).get("total_usd") or 0.0)
    return round(total, 6)


def budget_room(estimate: float, budget: float = BUDGET_USD, margin: float = MARGIN_USD) -> bool:
    """budget is the whole ladder's credit (all ledgers), not one step's."""
    return round(ladder_spend() + estimate, 6) <= round(budget - margin, 6)


def namespace(rung: str) -> str:
    return f"ladder_{rung}"


# ---- pure parts (no database, no network) ---------------------------------------------------

def oracle_context(q: dict) -> str:
    """The gold sessions in lme_generate.build_full_context_prompt's history format, in haystack order."""
    gold = set(q.get("answer_session_ids") or [])
    history = ""
    i = 0
    for sid, date, sess in zip(q["haystack_session_ids"], q["haystack_dates"], q["haystack_sessions"]):
        if sid not in gold:
            continue
        i += 1
        body = ""
        for turn in sess:
            body += f"\n\n{turn['role']}: {(turn.get('content') or '').strip()}"
        history += f"\n### Session {i}:\nSession Date: {date}\nSession Content:\n{body}\n"
    return history


def build_prompt(rung: str, q: dict, hermes_block: str | None = None) -> tuple[str, str]:
    """(prompt, context). hermes rungs need the prefetch block."""
    kind = RUNGS[rung]["context"]
    if kind == "none":
        return NO_RETRIEVAL_TEMPLATE.format(q["question"]), ""
    if kind == "oracle":
        ctx = oracle_context(q)
    else:
        if hermes_block is None:
            raise ValueError(f"{rung} needs a prefetch block")
        ctx = hermes_block
    return HISTORY_TEMPLATE.format(ctx, q["question_date"], q["question"]), ctx


def estimate_usd(model: str, prompt_chars: int, output_tokens: int) -> float:
    pin, pout = PRICES[model]
    return prompt_chars / 4 * pin + output_tokens * pout


def plan_rows(dataset: list[dict], hermes_cap_tokens: dict | None = None) -> dict:
    """Estimated answer cost per rung from the dataset alone. hermes rungs assume a full block
    (cap tokens * 4 chars), so their estimate is an upper bound on the context."""
    caps = hermes_cap_tokens or {"baseline": 1080, "cap_4000": 4000}
    out = {}
    for rung, spec in RUNGS.items():
        model = spec["reader"]
        typical = upper = 0.0
        for q in dataset:
            if spec["context"] == "hermes":
                chars = len(HISTORY_TEMPLATE) + len(q["question"]) + 40 + caps[spec["arm"]] * 4
            else:
                chars = len(build_prompt(rung, q)[0])
            typical += estimate_usd(model, chars, TYPICAL_OUTPUT_TOKENS)
            upper += estimate_usd(model, chars, GEN_LENGTH)
        out[rung] = {"reader": model, "questions": len(dataset),
                     "answer_usd_typical": round(typical, 2), "answer_usd_upper": round(upper, 2)}
    return out


def accuracy(labels: dict) -> float | None:
    return round(sum(1 for v in labels.values() if v) / len(labels), 4) if labels else None


def paired_delta(a: dict, b: dict, *, iters: int = 2000, seed: int = 0) -> dict:
    """a minus b on the questions both judged: delta, a 95% paired bootstrap interval, flips."""
    common = sorted(set(a) & set(b))
    n = len(common)
    if not n:
        return {"questions": 0, "delta": None, "ci95": None, "gained": 0, "lost": 0}
    diffs = [int(bool(a[q])) - int(bool(b[q])) for q in common]
    delta = sum(diffs) / n
    rng = random.Random(seed)
    boots = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(iters))
    lo, hi = boots[int(0.025 * (iters - 1))], boots[int(0.975 * (iters - 1))]
    return {"questions": n, "delta": round(delta, 4), "ci95": [round(lo, 4), round(hi, 4)],
            "gained": sum(1 for d in diffs if d > 0), "lost": sum(1 for d in diffs if d < 0)}


def paired_by_type(a: dict, b: dict, qtype: dict) -> dict:
    """Per question type, on the questions both rungs judged: n, correct on each side, flips."""
    out: dict = {}
    for q in sorted(set(a) & set(b)):
        t = out.setdefault(qtype.get(q, "unknown"), {"questions": 0, "correct": 0, "correct_minus": 0,
                                                    "gained": 0, "lost": 0})
        t["questions"] += 1
        t["correct"] += int(bool(a[q]))
        t["correct_minus"] += int(bool(b[q]))
        t["gained"] += int(bool(a[q]) and not b[q])
        t["lost"] += int(bool(b[q]) and not a[q])
    return dict(sorted(out.items()))


def reference_matches(answers: dict) -> dict:
    """Per hermes rung with a reference trace: answered blocks whose SHA-256 equals the free trace's."""
    out = {}
    for rung, spec in RUNGS.items():
        name = spec.get("reference_trace")
        rows = answers.get(rung) or {}
        if not name or not rows:
            continue
        ref = _load_jsonl(lme_paths.TRACE_DIR / name)
        common = [q for q in rows if q in ref]
        out[rung] = {"reference_trace": name, "compared": len(common), "identical": sum(
            1 for q in common if rows[q].get("context_sha256") == ref[q].get("injected_sha256"))}
    return out


def ledger_totals() -> dict:
    out = {}
    if lme_paths.LEDGER_DIR.is_dir():
        for path in sorted(lme_paths.LEDGER_DIR.glob("*.json")):
            if path.stem.startswith(("ladder_", "judge_ladder_")):
                data = json.loads(path.read_text())
                out[path.stem] = {"usd": round(float(data.get("total_usd") or 0.0), 6), "calls": int(data.get("calls") or 0)}
    return out


def _mean(values, nd=4):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), nd) if vals else None


def _pct(values, q):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    return round(vals[min(len(vals) - 1, int(round(q * (len(vals) - 1))))], 4)


def rung_summary(answers: dict, judged: dict) -> dict:
    """answers/judged map question_id -> trace row / judged row. Numbers only."""
    labels = {q: bool(r.get("label_correct")) for q, r in judged.items()}
    types: dict = {}
    for q, r in judged.items():
        types.setdefault(r.get("question_type") or "unknown", {})[q] = labels[q]
    rows = list(answers.values())
    costs = [r.get("cost_usd") for r in rows if isinstance(r.get("cost_usd"), (int, float))]
    return {
        "answered": len(answers), "judged": len(judged),
        "accuracy": accuracy(labels),
        "correct": sum(1 for v in labels.values() if v),
        "by_type": {t: {"questions": len(v), "correct": sum(1 for x in v.values() if x), "accuracy": accuracy(v)}
                    for t, v in sorted(types.items())},
        "abstention": accuracy({q: v for q, v in labels.items() if q.endswith("_abs")}),
        "answer_failed": sum(1 for r in rows if r.get("answer_failed")),
        "derived_from_reused_rung": sum(1 for r in rows if r.get("derived_from")),
        "mean_context_tokens": _mean([r.get("context_tokens") for r in rows], 1),
        "mean_prompt_tokens": _mean([r.get("prompt_tokens") for r in rows], 1),
        "answer_usd_total": round(sum(costs), 4) if costs else None,
        "judge_usd_total": round(sum(float(r.get("cost_usd") or 0.0) for r in judged.values()), 4),
        "answer_usd_per_question": round(sum(costs) / len(costs), 6) if costs else None,
        "answer_usd_reported_for": len(costs),
        "retrieval_latency_s": {"p50": _pct([r.get("lookup_latency_s") for r in rows], 0.5),
                                "p95": _pct([r.get("lookup_latency_s") for r in rows], 0.95)},
        "llm_calls_at_ingest": 0,
    }


def same_context(a: dict, b: dict) -> dict:
    common = [q for q in a if q in b]
    return {"compared": len(common),
            "identical_context_sha256": sum(1 for q in common
                                            if a[q].get("context_sha256") == b[q].get("context_sha256"))}


def summarize_rows(answers: dict, judged: dict) -> dict:
    """answers/judged map rung -> {question_id: row}."""
    rungs: dict[str, object] = {}
    labels = {}
    for rung in RUNGS:
        if not judged.get(rung):
            rungs[rung] = "not run"
            continue
        entry = {"spec": RUNGS[rung], **rung_summary(answers.get(rung) or {}, judged[rung]),
                 "output_limit": output_limit_report(answers.get(rung) or {}, judged[rung])}
        rungs[rung] = entry
        labels[rung] = {q: bool(r.get("label_correct")) for q, r in judged[rung].items()}
        twin = RUNGS[rung].get("same_context_as")
        if twin and answers.get(twin) and answers.get(rung):
            entry["same_context_as_twin"] = same_context(answers[rung], answers[twin])
    qtype = {q: r.get("question_type") or "unknown" for rows in judged.values() for q, r in (rows or {}).items()}
    decomposition = {}
    for name, hi, lo, decision in DECOMPOSITION:
        if hi in labels and lo in labels:
            decomposition[name] = {"rung": hi, "minus": lo, "decision": decision, **paired_delta(labels[hi], labels[lo]),
                                   "by_type": paired_by_type(labels[hi], labels[lo], qtype)}
        else:
            decomposition[name] = {"rung": hi, "minus": lo, "decision": decision, "delta": "not measured yet"}
    return {"rungs": rungs, "decomposition": decomposition, "external": EXTERNAL}


# ---- spending commands (Ray's machine) ------------------------------------------------------

def _load_jsonl(path: Path) -> dict:
    out = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out[row["question_id"]] = row
    return out


def _require_spend(confirm: bool, what: str) -> None:
    if not confirm:
        raise SystemExit(f"refusing: {what} spends money; rerun with --confirm-spend after 'plan'")


def reference_hashes(rung: str) -> dict | None:
    """question_id -> injected_sha256 from the free retrieval trace this rung's blocks must reproduce."""
    name = RUNGS[rung].get("reference_trace")
    if not name:
        return None
    path = lme_paths.TRACE_DIR / name
    if not path.exists():
        raise SystemExit(f"refusing: {rung} must reproduce {name}, which is not in {lme_paths.TRACE_DIR}; "
                         "run the span-width exit first (free)")
    return {qid: r.get("injected_sha256") for qid, r in _load_jsonl(path).items()}


def block_matches(reference: dict | None, qid: str, block: str) -> bool:
    if reference is None:
        return True
    return reference.get(qid) == hashlib.sha256(block.encode()).hexdigest()


def answer(rung: str, max_usd: float, confirm: bool, limit: int | None, questions: int | None = None,
           budget: float = BUDGET_USD) -> None:
    _require_spend(confirm, "answer")
    from lme_openrouter_client import Ledger, SpendCapHit, call_openrouter
    from scripts.eval_answer_only import NOT_MEASURED, reported_cost
    from scripts.eval_sweep_arms import answer_failure_fields

    from hermes_librarian.tokens import count_tokens

    spec = RUNGS[rung]
    dataset = json.load(open(lme_paths.dataset_path()))
    path = lme_paths.TRACE_DIR / f"{namespace(rung)}.jsonl"
    done = _load_jsonl(path)
    provider = None
    owner_map: dict = {}
    reference = reference_hashes(rung)
    if spec["context"] == "hermes":
        provider, owner_map, ingested = _hermes_provider(spec["arm"])
        todo = [q for q in dataset if q["question_id"] in ingested and q["question_id"] not in done]
    else:
        todo = [q for q in dataset if q["question_id"] not in done]
    keep = subset_ids(dataset, questions)
    todo = [q for q in todo if q["question_id"] in keep]
    reuse = _load_jsonl(lme_paths.TRACE_DIR / f"{namespace(spec['reuse_from'])}.jsonl") if spec.get("reuse_from") else {}
    base_rows = _load_jsonl(lme_paths.TRACE_DIR / f"{namespace(spec['uncut_of'])}.jsonl") if spec.get("uncut_of") else {}
    if spec.get("uncut_of"):
        todo = [q for q in todo if q["question_id"] in base_rows]  # only questions the base rung answered
    max_tokens = int(spec.get("max_tokens") or GEN_LENGTH)
    if limit is not None:
        todo = todo[:limit]
    ledger = Ledger(namespace(rung), cap_usd=float(max_usd))
    print(f"{rung}: reader {spec['reader']}, {len(done)} done, {len(todo)} to answer, "
          f"ledger ${ledger.total_usd:.4f} of ${max_usd}", flush=True)
    for q in todo:
        qid = q["question_id"]
        block, latency = None, None
        base_row = base_rows.get(qid)
        if base_row is not None and not output_capped(base_row):
            with open(path, "a") as fh:  # finished under the limit: a larger limit changes nothing
                fh.write(json.dumps({**base_row, "condition": namespace(rung), "rung": rung, "cost_usd": 0.0,
                                     "derived_from": spec["uncut_of"]}) + "\n")
            continue
        if provider is not None:
            owner = owner_map[qid]
            _init_owner(provider, owner)
            span = spec.get("span")
            if span:
                provider.config.full_span_cap = int(span["full_span_cap"])
            for key, value in (spec.get("flags") or {}).items():
                setattr(provider.config, key, value)
            t0 = time.monotonic()
            with _width(span):
                block = provider.prefetch(q["question"], session_id=f"{owner}:gen:q") or ""
            latency = time.monotonic() - t0
            if not block_matches(reference, qid, block):
                raise SystemExit(f"refusing: {rung} block for {qid} differs from {spec['reference_trace']}; "
                                 "nothing was sent to the model for it")
        prompt, ctx = build_prompt(rung, q, block)
        if base_row is not None and base_row.get("context_sha256") != hashlib.sha256(ctx.encode()).hexdigest():
            raise SystemExit(f"refusing: {rung} context for {qid} differs from {spec['uncut_of']}'s; "
                             "nothing was sent to the model for it")
        twin = reuse.get(qid)
        if twin and twin.get("context_sha256") == hashlib.sha256(ctx.encode()).hexdigest():
            row = {**twin, "condition": namespace(rung), "rung": rung, "cost_usd": 0.0,
                   "derived_from": spec["reuse_from"], "lookup_latency_s": latency}
            with open(path, "a") as fh:
                fh.write(json.dumps(row) + "\n")
            continue
        est = estimate_usd(spec["reader"], len(prompt), max_tokens)
        if not budget_room(est, budget):
            print(f"BUDGET STOP: ladder spend ${ladder_spend():.4f} + est ${est:.4f} would pass "
                  f"${budget - MARGIN_USD:.2f} (credit ${budget}, margin ${MARGIN_USD}); stopping cleanly",
                  flush=True)
            break
        try:
            ledger.check_room(est)
        except SpendCapHit as e:
            print(f"SPEND CAP HIT, stopping cleanly: {e}", flush=True)
            break
        result = call_openrouter(spec["reader"], prompt, max_tokens)
        cost = reported_cost(result)
        ledger.record(est if cost == NOT_MEASURED else cost, {"question_id": qid, "condition": namespace(rung)})
        row = {"question_id": qid, "condition": namespace(rung), "rung": rung, "model": spec["reader"],
               "temperature": 0.0, "max_tokens": max_tokens, "hypothesis": result["content"],
               "prompt_tokens": result["prompt_tokens"], "completion_tokens": result["completion_tokens"],
               "cost_usd": cost, "context_tokens": count_tokens(ctx) if ctx else 0,
               "context_sha256": hashlib.sha256(ctx.encode()).hexdigest(), "lookup_latency_s": latency}
        row.update(answer_failure_fields(result))
        with open(path, "a") as fh:
            fh.write(json.dumps(row) + "\n")
        print(f"  {qid}: ctx {row['context_tokens']} tok, cost={cost} (ledger ${ledger.total_usd:.4f})", flush=True)
    if provider is not None:
        provider.shutdown()


def _width(span: dict | None):
    from contextlib import nullcontext

    if not span:
        return nullcontext()
    from lme_span_width_exit import span_width

    return span_width(int(span["width"]))


def _hermes_provider(arm_name: str):
    from scripts.eval_answer_only import apply_baseline, validate_harness_dsn
    from scripts.eval_sweep_arms import BASELINE_ARM, SWEEP_ARMS, apply_arm

    from hermes_librarian.config import load_config
    from hermes_librarian.provider import HermesLibrarianMemoryProvider

    cfg = load_config()
    validate_harness_dsn(cfg.dsn)  # before provider init, which applies migrations
    ckpt = json.load(open(lme_paths.CHECKPOINT_PATH))
    apply_baseline(cfg)
    apply_arm(cfg, BASELINE_ARM if arm_name == "baseline" else SWEEP_ARMS[arm_name])  # process exits after
    cfg.tiered_injection = True
    provider = HermesLibrarianMemoryProvider(config=cfg)
    return provider, ckpt["owner_map"], set(ckpt["done"])


def _init_owner(provider, owner: str) -> None:
    for _attempt in range(12):
        provider.initialize(session_id=f"{owner}:gen", agent_identity=owner)
        if getattr(provider, "pool", None) is not None and getattr(provider, "store", None) is not None:
            provider.config.tiered_injection = True
            return
        time.sleep(10)
    raise SystemExit("provider init incomplete after retries; no row written")


def judge(rung: str, max_usd: float, confirm: bool, budget: float = BUDGET_USD) -> None:
    _require_spend(confirm, "judge")
    from types import SimpleNamespace

    import lme_judge

    ns = namespace(rung)
    copied = copy_derived_verdicts(rung)
    if copied:
        src = RUNGS[rung].get("reuse_from") or RUNGS[rung].get("uncut_of")
        print(f"{rung}: {copied} verdicts copied from {src} (same answer, no API call)")
    room = round(budget - MARGIN_USD - ladder_spend(), 4)
    cap = min(float(max_usd), max(0.0, room))
    print(f"{rung}: judge cap ${cap:.4f} (asked ${max_usd}, budget room ${room:.4f})", flush=True)
    lme_judge._judge(SimpleNamespace(arm=ns, condition=None, judge_cap_usd=cap, cpu_only=False),
                     ns, ns, JUDGE)


def copy_derived_verdicts(rung: str) -> int:
    """Write this rung's verdict for every derived answer from the reused rung's judged row (same
    question, byte-identical block and answer), so the judge skips them. Returns how many were copied."""
    src = RUNGS[rung].get("reuse_from") or RUNGS[rung].get("uncut_of")
    if not src:
        return 0
    answers = _load_jsonl(lme_paths.TRACE_DIR / f"{namespace(rung)}.jsonl")
    theirs = _load_jsonl(lme_paths.JUDGE_DIR / f"{namespace(src)}.jsonl")
    out_path = lme_paths.JUDGE_DIR / f"{namespace(rung)}.jsonl"
    mine = _load_jsonl(out_path)
    n = 0
    with open(out_path, "a") as fh:
        for qid, row in answers.items():
            if row.get("derived_from") == src and qid in theirs and qid not in mine:
                fh.write(json.dumps({**theirs[qid], "condition": namespace(rung), "cost_usd": 0.0,
                                     "derived_from": src}) + "\n")
                n += 1
    return n


def output_limit_report(rows: dict, judged: dict | None = None, *, split: bool = False) -> dict:
    """Counts only: answers at the output limit or empty. With split (diagnose-output only, never the
    committed summary): judged accuracy among capped and uncapped answers. The uncapped figure is not a
    score: capped answers skew to harder questions, so dropping them inflates accuracy."""
    from hermes_librarian.tokens import count_tokens

    capped = {q for q, r in rows.items() if output_capped(r)}
    hidden = [int(r.get("completion_tokens") or 0) - count_tokens(str(r.get("hypothesis") or ""))
              for q, r in rows.items() if q in capped and not r.get("answer_failed")]
    out = {"answers": len(rows), "capped_or_empty": len(capped),
           "empty_or_failed": sum(1 for r in rows.values() if r.get("answer_failed")
                                  or not str(r.get("hypothesis") or "").strip()),
           "max_completion_tokens": max((int(r.get("completion_tokens") or 0) for r in rows.values()), default=0),
           "median_completion_tokens": _pct([r.get("completion_tokens") for r in rows.values()], 0.5),
           "capped_median_tokens_not_in_reply": _pct(hidden, 0.5)}
    if judged and split:
        lab = {q: bool(r.get("label_correct")) for q, r in judged.items()}
        out["accuracy_capped"] = accuracy({q: v for q, v in lab.items() if q in capped})
        out["accuracy_not_capped"] = accuracy({q: v for q, v in lab.items() if q not in capped})
    return out


def diagnose_output() -> None:
    for rung in RUNGS:
        rows = _load_jsonl(lme_paths.TRACE_DIR / f"{namespace(rung)}.jsonl")
        if rows:
            judged = _load_jsonl(lme_paths.JUDGE_DIR / f"{namespace(rung)}.jsonl")
            print(rung, json.dumps(output_limit_report(rows, judged, split=True)))


def run_schedule(confirm: bool) -> None:
    """Answer then judge every SCHEDULE step in priority order, inside the overall budget."""
    _require_spend(confirm, "run-schedule")
    for rung, questions in SCHEDULE:
        if not budget_room(0.01):
            print(f"BUDGET STOP before {rung}: ladder spend ${ladder_spend():.4f}", flush=True)
            return
        print(f"== {rung} ({questions or 'all'} questions); ladder spend so far ${ladder_spend():.4f}", flush=True)
        answer(rung, BUDGET_USD, True, None, questions)
        judge(rung, BUDGET_USD, True)
    print(f"schedule done; ladder spend ${ladder_spend():.4f} of ${BUDGET_USD}", flush=True)


def summarize(out: Path, git_sha: str) -> None:
    from lme_span_width_exit import assert_aggregate_only
    from scripts.eval_answer_only import write_harness_json

    answers = {r: _load_jsonl(lme_paths.TRACE_DIR / f"{namespace(r)}.jsonl") for r in RUNGS}
    judged = {r: _load_jsonl(lme_paths.JUDGE_DIR / f"{namespace(r)}.jsonl") for r in RUNGS}
    from lme_span_width_exit import _load as _load_sw
    from lme_span_width_exit import compare_sha, trace_path

    default_vs_judged = compare_sha(_load_sw(trace_path("default")), _load_sw(trace_path("w400_f8")))
    doc = {"what": "Gap ladder: LongMemEval-S accuracy by rung, one architecture decision per step",
           "git_sha": git_sha, "judge": JUDGE, "result": summarize_rows(answers, judged),
           "verification": {"blocks_vs_free_traces": reference_matches(answers),
                            "shipped_default_vs_judged_w400_f8": default_vs_judged},
           "spend": {"ledgers": ledger_totals(), "total_usd": ladder_spend()},
           "notes": ["Accuracy, counts, costs and latencies only; no question, answer, model reply or turn text.",
                     "Deltas are paired on the questions both rungs judged, with a 95% bootstrap interval.",
                     "EXTERNAL figures are self-reported by their vendors and are not hermes-memory measurements."]}
    assert_aggregate_only(doc)
    write_harness_json(doc, out)
    print(f"wrote {out}")


TYPE_ABBR = {"knowledge-update": "KU", "multi-session": "MS", "single-session-assistant": "SSA",
             "single-session-preference": "SSP", "single-session-user": "SSU", "temporal-reasoning": "TR"}


def _usd(x) -> str:
    return "n/a" if x is None else f"${x:.2f}"


def render_report(doc: dict, source: str) -> str:
    """Markdown for RESULTS.md from a committed summary JSON. Every number comes from `doc`; nothing typed."""
    res = doc["result"]
    rungs = res["rungs"]
    types = list(TYPE_ABBR)
    lines = [f"Source: [`{Path(source).name}`]({source}) (commit `{doc.get('git_sha')}`, judge `{doc.get('judge')}`). "
             "Columns are correct/total per question type: " + ", ".join(f"{v} {k}" for k, v in TYPE_ABBR.items()) + ".",
             "",
             "| Rung | Reader | Questions | Overall | " + " | ".join(TYPE_ABBR.values()) +
             " | Context tokens (mean) | Answer cost | Judge cost | Capped or empty answers | Reused verdicts |",
             "|---|---|---|---|" + "---|" * len(types) + "---|---|---|---|---|"]
    for name, r in rungs.items():
        if not isinstance(r, dict):
            lines.append(f"| `{name}` | {RUNGS.get(name, {}).get('reader', '')} | not run |" + " |" * (len(types) + 6))
            continue
        bt = r.get("by_type") or {}
        cells = [f"{bt[t]['correct']}/{bt[t]['questions']}" if t in bt else "-" for t in types]
        ol = r.get("output_limit") or {}
        lines.append(f"| `{name}` | `{r['spec']['reader']}` | {r['judged']} | {r['correct']}/{r['judged']} = "
                     f"{r['accuracy']:.3f} | " + " | ".join(cells) + f" | {r.get('mean_context_tokens')} | "
                     f"{_usd(r.get('answer_usd_total'))} | {_usd(r.get('judge_usd_total'))} | "
                     f"{ol.get('capped_or_empty', 'n/a')} | {r.get('derived_from_reused_rung', 0)} |")
    lines += ["", "Paired differences (rung minus the other, on the questions both judged; 95% bootstrap interval):", "",
              "| Decision | Rung − other | Questions | Delta | 95% CI | Gained | Lost | Per type (gained/lost) |",
              "|---|---|---|---|---|---|---|---|"]
    for name, d in res["decomposition"].items():
        if d.get("delta") == "not measured yet" or d.get("delta") is None:
            lines.append(f"| {name} | `{d['rung']}` − `{d['minus']}` | | not measured yet | | | | |")
            continue
        per = ", ".join(f"{TYPE_ABBR.get(t, t)} +{v['gained']}/−{v['lost']}" for t, v in (d.get("by_type") or {}).items())
        lo, hi = d["ci95"]
        lines.append(f"| {name} | `{d['rung']}` − `{d['minus']}` | {d['questions']} | {d['delta']:+.3f} | "
                     f"[{lo:+.3f}, {hi:+.3f}] | {d['gained']} | {d['lost']} | {per} |")
    ver = doc.get("verification") or {}
    lines += ["", "Verification:"]
    for rung, v in (ver.get("blocks_vs_free_traces") or {}).items():
        lines.append(f"- `{rung}`: {v['identical']} of {v['compared']} injected blocks byte-identical to `{v['reference_trace']}`.")
    dv = ver.get("shipped_default_vs_judged_w400_f8") or {}
    if dv.get("compared"):
        lines.append(f"- Shipped defaults (`default-check`): {dv['identical_injected_sha256']} of {dv['compared']} blocks "
                     "byte-identical to the judged 8 × 400 arm.")
    sp = doc.get("spend") or {}
    if sp:
        lines.append(f"- Spend recorded by the ladder ledgers: {_usd(sp.get('total_usd'))} "
                     f"({sum(v['calls'] for v in (sp.get('ledgers') or {}).values())} billed calls).")
    return "\n".join(lines) + "\n"


def report(summary: Path, out: Path | None) -> None:
    doc = json.loads(Path(summary).read_text())
    rel = f"500_run/artifacts/committed/{Path(summary).name}"
    text = render_report(doc, rel)
    if out:
        Path(out).write_text(text)
        print(f"wrote {out}")
    else:
        print(text)


def plan() -> None:
    dataset = json.load(open(lme_paths.dataset_path()))
    rows = plan_rows(dataset)
    judge_each = round(len(dataset) * estimate_usd(JUDGE, 1200, 5), 2)
    total = 0.0
    for rung, r in rows.items():
        total += r["answer_usd_typical"] + judge_each
        print(f"{rung:18s} reader {r['reader']:28s} answer ~${r['answer_usd_typical']:.2f} "
              f"(cap estimate ${r['answer_usd_upper']:.2f}) + judge ~${judge_each:.2f}  (all 500)")
    print(f"every rung on all 500, typical: ~${total:.2f}")
    print(f"\nSCHEDULE inside ${BUDGET_USD} (stops at ${BUDGET_USD - MARGIN_USD:.2f}), in run order:")
    running = 0.0
    for rung, questions in SCHEDULE:
        frac = len(subset_ids(dataset, questions)) / len(dataset)
        step = (rows[rung]["answer_usd_typical"] + judge_each) * frac
        if RUNGS[rung].get("reuse_from"):
            step *= 0.25  # most blocks match the reused rung and cost nothing; a rough guess
        running += step
        flag = "" if running <= BUDGET_USD - MARGIN_USD else "  <- likely cut by the budget"
        print(f"  {rung:18s} {questions or len(dataset):>3} questions ~${step:.2f}  running ~${running:.2f}{flag}")
    print(f"ladder ledgers so far: ${ladder_spend():.4f}. Nothing has been spent by 'plan'.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    a = sub.add_parser("answer")
    a.add_argument("--rung", choices=tuple(RUNGS), required=True)
    a.add_argument("--max-usd", type=float, required=True)
    a.add_argument("--confirm-spend", action="store_true")
    a.add_argument("--limit", type=int, default=None)
    a.add_argument("--questions", type=int, default=None, help="stratified subset size (default all)")
    a.add_argument("--budget-usd", type=float, default=BUDGET_USD,
                   help="the whole ladder's credit across all ledgers (stops $0.50 under it)")
    j = sub.add_parser("judge")
    j.add_argument("--rung", choices=tuple(RUNGS), required=True)
    j.add_argument("--max-usd", type=float, required=True)
    j.add_argument("--confirm-spend", action="store_true")
    j.add_argument("--budget-usd", type=float, default=BUDGET_USD)
    sub.add_parser("diagnose-output")
    rp = sub.add_parser("report")
    rp.add_argument("--summary", type=Path, required=True)
    rp.add_argument("--out", type=Path, default=None)
    rs = sub.add_parser("run-schedule")
    rs.add_argument("--confirm-spend", action="store_true")
    s = sub.add_parser("summarize")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--git-sha", default="not recorded")
    args = ap.parse_args(argv)
    if args.cmd == "plan":
        plan()
    elif args.cmd == "answer":
        answer(args.rung, args.max_usd, args.confirm_spend, args.limit, args.questions, args.budget_usd)
    elif args.cmd == "diagnose-output":
        diagnose_output()
    elif args.cmd == "report":
        report(args.summary, args.out)
    elif args.cmd == "run-schedule":
        run_schedule(args.confirm_spend)
    elif args.cmd == "judge":
        judge(args.rung, args.max_usd, args.confirm_spend, args.budget_usd)
    else:
        summarize(args.out, args.git_sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
